"""Import a Joystick Gremlin (R13/R14) profile + the Star Citizen layout it feeds."""
import xml.etree.ElementTree as ET
from .model import empty_profile, BUTTONS, slot, axis_cfg
from .sc import read_layout

VJOY_AXIS = {1: 'x', 2: 'y', 3: 'z', 4: 'rotx', 5: 'roty', 6: 'rotz', 7: 'slider1', 8: 'slider2'}
PHYS_AXIS = {1: 'X', 2: 'Y', 3: 'T1', 4: 'A1X', 5: 'A1Y', 6: 'TWIST'}
BTN_BY_NUM = {b[2][1]: b[0] for b in BUTTONS if b[2][0] == 'btn'}
HAT_DIRS = {'up': 'A1_U', 'right': 'A1_R', 'down': 'A1_D', 'left': 'A1_L'}
MODE_SET = {'v_master_mode_set_nav', 'v_master_mode_set_scm'}


def _props(a):
    return {p.findtext('name'): p.findtext('value') for p in a.findall('property')}


def import_gremlin(gremlin_path, layout_path, name=None):
    g = ET.parse(gremlin_path).getroot()
    binds, extra = read_layout(layout_path)
    prof = empty_profile(name or 'Imported')
    prof['extra'] = extra
    notes = []

    devs = {}
    for d in g.find('devices'):
        nm = (d.findtext('device-name') or '').strip()
        devs[d.findtext('device-id')] = 'L' if nm.endswith(' L') or nm.endswith('L') and not nm.endswith('R') else 'R'
    lib = {a.get('id'): a for a in g.find('library').findall('action')}
    lib_root = g.find('library')

    def vjoy_key(p):
        t = p.get('vjoy-input-type') or p.get('input-type')
        dev = p.get('vjoy-device-id') or p.get('vjoy-id')
        n = p.get('vjoy-input-id') or p.get('input-id')
        if t == 'button':
            return 'js%s_button%s' % (dev, n)
        if t == 'axis':
            return 'js%s_%s' % (dev, VJOY_AXIS.get(int(n), 'x'))
        if t == 'hat':
            return 'js%s_hat%s' % (dev, n)
        return None

    def collect(aid, out, ctx):
        """Walk an action tree. out: dict gesture -> list of vjoy keys; also mouse/curve info in ctx."""
        a = lib.get(aid)
        if a is None:
            return
        t = a.get('type')
        p = _props(a)
        if t == 'root':
            for c in a.find('actions').findall('action-id'):
                collect(c.text, out, ctx)
        elif t == 'map-to-vjoy':
            k = vjoy_key(p)
            if k:
                out.setdefault(ctx.get('gesture', 'press'), []).append(k)
                if p.get('button-inverted') == 'True':
                    ctx['inverted_button'] = True
        elif t == 'tempo':
            for c in a.find('short-actions').findall('action-id'):
                collect(c.text, out, dict(ctx, gesture='press'))
            for c in a.find('long-actions').findall('action-id'):
                collect(c.text, out, dict(ctx, gesture='hold'))
        elif t == 'macro':
            for ma in a.findall('macro-action'):
                if ma.get('type') == 'vjoy':
                    mp = _props(ma)
                    if mp.get('input-type') == 'button':
                        k = 'js%s_button%s' % (mp.get('vjoy-id'), mp.get('input-id'))
                        lst = out.setdefault(ctx.get('gesture', 'press'), [])
                        if k not in lst:
                            lst.append(k)
        elif t == 'change-mode':
            ctx['mode_change'] = True
        elif t == 'response-curve':
            pts = [tuple(map(float, q.findtext('value').split(','))) for q in a.find('control-points').findall('property')]
            if len(pts) >= 2 and pts[0][1] > pts[-1][1]:
                ctx['invert'] = True
        elif t == 'map-to-mouse':
            d = int(p.get('direction', '0'))
            # Gremlin: 0/180 = horizontal motion, 90/270 = vertical motion
            ctx['mouse'] = {'axis': 'y' if d in (90, 270) else 'x',
                            'speed': int(p.get('max-speed', '1500'))}
        # other action types (description, etc.) are ignored

    def entries(keys):
        out = []
        for k in keys:
            for e in binds.get(k, []):
                if e['a'] in MODE_SET:
                    e = {'m': 'spaceship_general', 'a': 'v_master_mode_cycle'}
                if e not in out:
                    out.append(dict(e))
        return out

    for inp in g.find('inputs'):
        mode = inp.findtext('mode')
        if mode not in ('SCM Mode', 'Modifier'):
            continue
        side = devs.get(inp.findtext('device-id'), 'R')
        layer = 'mod' if mode == 'Modifier' else 'normal'
        itype = inp.findtext('input-type')
        iid = int(inp.findtext('input-id'))
        out, ctx = {}, {}
        collect(inp.find('action-configuration/root-action').text, out, ctx)
        if itype == 'button':
            ctl = BTN_BY_NUM.get(iid)
            if ctl is None:
                continue
            for gest, keys in out.items():
                es = entries(keys)
                if gest == 'hold' and ctx.get('mode_change') and ctl == 'A2' and side == 'L':
                    es = [{'m': 'spaceship_general', 'a': 'v_master_mode_cycle'}]
                dst = slot(prof, side, ctl, layer, gest, create=True)
                for e in es:
                    if e not in dst:
                        dst.append(e)
        elif itype == 'hat':
            for key in out.get('press', []):
                for dname, ctl in HAT_DIRS.items():
                    dst = slot(prof, side, ctl, layer, 'press', create=True)
                    for e in entries([key + '_' + dname]):
                        if e not in dst:
                            dst.append(e)
        elif itype == 'axis' and layer == 'normal':
            ax = PHYS_AXIS.get(iid)
            if not ax:
                continue
            cfg = axis_cfg(prof, side, ax, create=True)
            cfg['invert'] = bool(ctx.get('invert'))
            if ctx.get('mouse'):
                cfg['mouse'] = ctx['mouse']
            for e in entries(out.get('press', [])):
                if e not in cfg['actions']:
                    cfg['actions'].append(e)

    # the modifier button: Gremlin's "temporary mode switch" on L D1
    prof['modifier'] = ['L', 'D1']
    # Hold actions that merely repeat the tap action (macro "re-press" tricks) are dropped.
    # If that empties the hold, a "reset view" on the tap side becomes the hold action.
    for side in ('L', 'R'):
        for ctl, layers in prof['binds'][side].items():
            for layer, gs in layers.items():
                press, hold = gs.get('press', []), gs.get('hold', [])
                if not hold:
                    continue
                hold[:] = [e for e in hold if e not in press]
                if not hold:
                    moved = [e for e in press if e['a'] == 'view_restore_defaults']
                    for e in moved:
                        press.remove(e)
                        hold.append(e)
                    if moved:
                        notes.append('%s %s: hold = reset view' % (side, ctl))
    # drop empty containers
    for side in ('L', 'R'):
        for ctl in list(prof['binds'][side]):
            for layer in list(prof['binds'][side][ctl]):
                for gst in list(prof['binds'][side][ctl][layer]):
                    if not prof['binds'][side][ctl][layer][gst]:
                        del prof['binds'][side][ctl][layer][gst]
                if not prof['binds'][side][ctl][layer]:
                    del prof['binds'][side][ctl][layer]
            if not prof['binds'][side][ctl]:
                del prof['binds'][side][ctl]
    return prof, notes
