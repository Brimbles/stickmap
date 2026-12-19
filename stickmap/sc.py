"""Star Citizen side: find the install, read the action catalog from Data.p4k,
import/export layout XML files."""
import os, glob, json, struct, mmap, zlib, re
import xml.etree.ElementTree as ET
from . import cryxml
from .model import (SIDES, BUTTON_IDS, LAYERS, GESTURES, AXIS_IDS, AXIS_CODE, SC_AXIS,
                    allocate, slot, axis_cfg, BUTTON_LABEL, SIDE_NAME)

HERE = os.path.dirname(os.path.abspath(__file__))
BUNDLED_CATALOG = os.path.join(HERE, 'data', 'catalog.json')
CACHE_DIR = os.path.join(os.path.expanduser('~'), '.cache', 'stickmap')

VDEV = {  # virtual devices StickMap creates
    'L': {'name': 'StickMap Left', 'vendor': 0x1209, 'product': 0x0A01},
    'R': {'name': 'StickMap Right', 'vendor': 0x1209, 'product': 0x0A02},
}
JS_INSTANCE = {'L': 1, 'R': 2}


def product_string(side):
    v = VDEV[side]
    return '%s  {%04X%04X-0000-0000-0000-504944564944}' % (v['name'], v['product'], v['vendor'])


# ---------------------------------------------------------------- install
def find_sc_dirs():
    """Return list of StarCitizen/<channel> folders (LIVE, PTU...) found under common Linux prefixes."""
    home = os.path.expanduser('~')
    pats = [
        home + '/Games/*/drive_c/Program Files/Roberts Space Industries/StarCitizen/*',
        home + '/Games/*/*/drive_c/Program Files/Roberts Space Industries/StarCitizen/*',
        home + '/.wine*/drive_c/Program Files/Roberts Space Industries/StarCitizen/*',
        home + '/.local/share/Steam/steamapps/compatdata/*/pfx/drive_c/Program Files/Roberts Space Industries/StarCitizen/*',
        home + '/.steam/steam/steamapps/compatdata/*/pfx/drive_c/Program Files/Roberts Space Industries/StarCitizen/*',
        home + '/.local/share/lutris/prefixes/*/drive_c/Program Files/Roberts Space Industries/StarCitizen/*',
    ]
    out = []
    for p in pats:
        for d in glob.glob(p):
            if os.path.isfile(os.path.join(d, 'Data.p4k')) and d not in out:
                out.append(d)
    out.sort(key=lambda d: (os.path.basename(d) != 'LIVE', d))
    return out


def mappings_dir(sc_dir):
    return os.path.join(sc_dir, 'user', 'client', '0', 'controls', 'mappings')


# ---------------------------------------------------------------- p4k
def p4k_read(path, wanted_suffixes):
    """Read files from a Data.p4k (zip64 + zstd). Returns {suffix: bytes}."""
    from compression import zstd
    want = [w.lower() for w in wanted_suffixes]
    res = {}
    with open(path, 'rb') as f:
        m = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            end = m.rfind(b'PK\x06\x06', max(0, len(m) - (1 << 20)))
            (_, _, _, _, _, _, _, ntot, cdsize, cdoff) = struct.unpack_from('<IQHHIIQQQQ', m, end)
            p = cdoff
            for _ in range(ntot):
                (sig, vm, vn, flag, meth, mt, md, crc, cs, us, nl, el, cl, dsk, ia, ea, lho) = \
                    struct.unpack_from('<IHHHHHHIIIHHHHHII', m, p)
                name = m[p + 46:p + 46 + nl].decode('utf8', 'replace').lower()
                hit = next((w for w in want if name.endswith(w)), None)
                if hit:
                    ex = m[p + 46 + nl:p + 46 + nl + el]
                    vals, q = [], 0
                    while q + 4 <= len(ex):
                        hid, hl = struct.unpack_from('<HH', ex, q)
                        if hid == 1:
                            vals = list(struct.unpack_from('<' + 'Q' * (min(hl, 24) // 8), ex, q + 4))
                        q += 4 + hl
                    it = iter(vals)
                    U = next(it) if us == 0xffffffff else us
                    C = next(it) if cs == 0xffffffff else cs
                    O = next(it) if lho == 0xffffffff else lho
                    (_, _, _, _, _, _, _, _, _, lnl, lel) = struct.unpack_from('<IHHHHHIIIHH', m, O)
                    d = m[O + 30 + lnl + lel:O + 30 + lnl + lel + C]
                    if meth == 100:
                        d = zstd.decompress(d)
                    elif meth == 8:
                        d = zlib.decompress(d, -15)
                    res[hit] = bytes(d)
                    if len(res) == len(want):
                        break
                p += 46 + nl + el + cl
        finally:
            m.close()
    return res


# ---------------------------------------------------------------- catalog
CAT_COLORS = {
    'Combat': (1.0, 0.36, 0.36), 'Flight': (1.0, 0.63, 0.25), 'Turret': (0.33, 0.64, 1.0),
    'Power': (0.25, 0.88, 0.88), 'Mining': (0.40, 0.90, 0.35), 'Salvage': (0.25, 0.78, 0.62),
    'Camera': (0.85, 0.50, 1.0), 'Misc': (0.95, 0.82, 0.35),
}


def category(actionmap, action):
    a = action.lower()
    if 'salvage' in a or actionmap == 'spaceship_salvage':
        return 'Salvage'
    if 'mining' in a or actionmap in ('spaceship_mining', 'mining'):
        return 'Mining'
    if actionmap.startswith('turret') or 'turret' in a:
        return 'Turret'
    if actionmap == 'spaceship_power' or a.startswith('v_power') or 'engineering' in a:
        return 'Power'
    if actionmap in ('spaceship_weapons', 'spaceship_missiles', 'spaceship_targeting', 'spaceship_targeting_advanced',
                     'spaceship_defensive', 'spaceship_auto_weapons') or 'weapon' in a or 'target' in a:
        return 'Combat'
    if actionmap in ('spaceship_view', 'view_director_mode', 'player_input_optical_tracking') or 'view' in a \
            or 'headtrack' in a or 'camera' in a or 'zoom' in a:
        return 'Camera'
    if actionmap in ('spaceship_movement', 'spaceship_quantum', 'spaceship_docking', 'IFCS_controls', 'vehicle_driver') \
            or a.startswith(('v_ifcs', 'v_strafe', 'v_afterburner', 'v_space_brake', 'v_master_mode')):
        return 'Flight'
    return 'Misc'


AXIS_NAMES = {'x', 'y', 'z', 'rotx', 'roty', 'rotz', 'slider1', 'slider2'}


def build_catalog(sc_dir):
    files = p4k_read(os.path.join(sc_dir, 'Data.p4k'),
                     ['libs\\config\\defaultprofile.xml', 'localization\\english\\global.ini'])
    root = cryxml.parse(files['libs\\config\\defaultprofile.xml'])
    loc = {}
    for line in files['localization\\english\\global.ini'].decode('utf-8-sig', 'replace').splitlines():
        k, sep, v = line.partition('=')
        if sep:
            loc[k.split(',')[0].strip().lower()] = v.strip()

    def L(s):
        if not s:
            return ''
        return loc.get(s.lstrip('@').lower(), '') if s.startswith('@') else s

    modes = {}
    for am in root.iter('ActivationMode'):
        modes[am.get('name')] = {k: am.get(k) for k in ('onPress', 'onHold', 'onRelease', 'multiTap',
                                                        'pressTriggerThreshold', 'releaseTriggerThreshold')}
    acts = []
    for am in root.iter('actionmap'):
        mname = am.get('name')
        mlabel = L(am.get('UILabel')) or mname
        for a in am.findall('action'):
            name = a.get('name')
            js = (a.get('joystick') or '').strip()
            axis = js in AXIS_NAMES or (a.get('optionGroup') is not None and not a.get('activationMode')
                                       and not a.get('onPress') and a.get('mouse') is None)
            if name.endswith('_mouse'):
                continue
            label = L(a.get('UILabel')) or name
            acts.append({'m': mname, 'a': name, 'label': label, 'group': mlabel,
                         'desc': L(a.get('UIDescription')), 'mode': a.get('activationMode') or '',
                         'axis': bool(axis), 'default_js': js, 'cat': category(mname, name),
                         'hidden': not a.get('UILabel')})
    return {'actions': acts, 'modes': modes}


class Catalog:
    def __init__(self, data):
        self.actions = data['actions']
        self.modes = data.get('modes', {})
        self.by_key = {(x['m'], x['a']): x for x in self.actions}
        self.by_name = {}
        for x in self.actions:
            self.by_name.setdefault(x['a'], x)

    def get(self, m, a):
        return self.by_key.get((m, a)) or self.by_name.get(a) or {
            'm': m, 'a': a, 'label': a, 'group': m, 'desc': '', 'mode': '', 'axis': False,
            'default_js': '', 'cat': category(m or '', a), 'hidden': True}

    def label(self, m, a):
        x = self.get(m, a)
        lab = x['label']
        if lab == a:  # unlabeled internal action: prettify
            lab = re.sub(r'^(v_|pl_|eva_|turret_)', '', a).replace('_', ' ').capitalize()
        return lab

    def search(self, text, axis=None, limit=300):
        t = text.lower().split()
        out = []
        for x in self.actions:
            if axis is not None and x['axis'] != axis:
                continue
            hay = (x['label'] + ' ' + x['group'] + ' ' + x['a']).lower()
            if all(w in hay for w in t):
                out.append(x)
        out.sort(key=lambda x: (x['hidden'], x['group'], x['label']))
        return out[:limit]


def load_catalog(sc_dir=None, log=print):
    """Catalog from the installed game (cached), else the bundled copy."""
    dirs = [sc_dir] if sc_dir else find_sc_dirs()
    for d in dirs:
        try:
            st = os.stat(os.path.join(d, 'Data.p4k'))
            key = '%d-%d' % (st.st_size, int(st.st_mtime))
            cpath = os.path.join(CACHE_DIR, 'catalog-%s.json' % key)
            if os.path.exists(cpath):
                with open(cpath) as f:
                    return Catalog(json.load(f)), d
            data = build_catalog(d)
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(cpath, 'w') as f:
                json.dump(data, f)
            return Catalog(data), d
        except Exception as e:  # noqa
            log('Could not read the action list from %s: %s' % (d, e))
    if os.path.exists(BUNDLED_CATALOG):
        with open(BUNDLED_CATALOG) as f:
            return Catalog(json.load(f)), (dirs[0] if dirs else None)
    log('Star Citizen not found: the action list is empty until you pick the game folder.')
    return Catalog({'actions': []}), (dirs[0] if dirs else None)


# ---------------------------------------------------------------- layout import
def read_layout(path):
    """Parse a Star Citizen layout/actionmaps XML.
    Returns (binds, extra): binds maps input string ('js1_button5') -> [entry]; extra = kb/mouse binds."""
    root = ET.parse(path).getroot()
    binds, extra = {}, []
    for am in root.iter('actionmap'):
        for ac in am.findall('action'):
            for rb in ac.findall('rebind'):
                inp = (rb.get('input') or '').strip()
                if not inp or inp.endswith('_'):
                    continue
                e = {'m': am.get('name'), 'a': ac.get('name')}
                if rb.get('activationMode'):
                    e['mode'] = rb.get('activationMode')
                if rb.get('multiTap'):
                    e['multitap'] = rb.get('multiTap')
                if inp.startswith('js'):
                    binds.setdefault(inp, []).append(e)
                elif inp.startswith(('kb', 'mo')):
                    e['input'] = inp
                    extra.append(e)
    return binds, extra


# ---------------------------------------------------------------- layout export
def duplicates(profile):
    """SC keeps one joystick binding per action: report actions placed on several controls."""
    seen = {}
    for side in SIDES:
        for ctl in BUTTON_IDS:
            for layer in LAYERS:
                for g in GESTURES:
                    for e in slot(profile, side, ctl, layer, g):
                        seen.setdefault((e['m'], e['a']), []).append((side, ctl, layer, g))
        for ax in AXIS_IDS:
            for e in axis_cfg(profile, side, ax)['actions']:
                seen.setdefault((e['m'], e['a']), []).append((side, ax, 'normal', 'axis'))
    return {k: v for k, v in seen.items() if len(v) > 1}


def describe_slot(s):
    side, ctl, layer, g = s
    txt = '%s %s' % (SIDE_NAME[side], BUTTON_LABEL.get(ctl, ctl))
    if layer == 'mod':
        txt += ' [M]'
    if g == 'hold':
        txt += ' [H]'
    return txt


def export_layout(profile, catalog, name='StickMap'):
    alloc = allocate(profile)
    root = ET.Element('ActionMaps', {'version': '1', 'optionsVersion': '2', 'rebindVersion': '2',
                                     'profileName': name})
    hdr = ET.SubElement(root, 'CustomisationUIHeader', {'label': name, 'description': 'Made with StickMap', 'image': ''})
    devs = ET.SubElement(hdr, 'devices')
    ET.SubElement(devs, 'keyboard', {'instance': '1'})
    ET.SubElement(devs, 'mouse', {'instance': '1'})
    ET.SubElement(devs, 'joystick', {'instance': '1'})
    ET.SubElement(devs, 'joystick', {'instance': '2'})
    for side in SIDES:
        ET.SubElement(root, 'options', {'type': 'joystick', 'instance': str(JS_INSTANCE[side]),
                                        'Product': product_string(side)})
    ET.SubElement(root, 'modifiers')

    rebinds = {}  # (m, a) -> list of attrib dicts

    def add(e, inp):
        at = {'input': inp}
        if e.get('mode'):
            at['activationMode'] = e['mode']
        if e.get('multitap'):
            at['multiTap'] = str(e['multitap'])
        rebinds.setdefault((e['m'], e['a']), []).append(at)

    for (side, ctl, layer, g), (vs, n) in sorted(alloc.items(), key=lambda kv: (kv[1][0], kv[1][1])):
        for e in slot(profile, side, ctl, layer, g):
            add(e, 'js%d_button%d' % (JS_INSTANCE[vs], n))
    for side in SIDES:
        for ax in AXIS_IDS:
            cfg = axis_cfg(profile, side, ax)
            if cfg.get('mouse'):
                continue
            for e in cfg['actions']:
                add(e, 'js%d_%s' % (JS_INSTANCE[side], SC_AXIS[AXIS_CODE[ax]]))
    for e in profile.get('extra', []):
        add(e, e['input'])
    # clear the game's default joystick binds we are not using, so nothing fires unexpectedly
    for x in catalog.actions:
        if x['default_js'] and (x['m'], x['a']) not in rebinds and not x['a'].startswith('flashui_') \
                and x['m'] not in ('debug', 'ui_textfield'):
            rebinds[(x['m'], x['a'])] = [{'input': 'js1_ '}]

    by_map = {}
    for (m, a), lst in rebinds.items():
        by_map.setdefault(m, {})[a] = lst
    for m in sorted(by_map):
        amel = ET.SubElement(root, 'actionmap', {'name': m})
        for a in sorted(by_map[m]):
            ael = ET.SubElement(amel, 'action', {'name': a})
            for at in by_map[m][a]:
                ET.SubElement(ael, 'rebind', at)
    ET.indent(root, ' ')
    return ET.tostring(root, encoding='unicode')


def install_layout(profile, catalog, sc_dir, name='StickMap'):
    d = mappings_dir(sc_dir)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, 'layout_%s_exported.xml' % re.sub(r'\W+', '_', name))
    with open(path, 'w') as f:
        f.write(export_layout(profile, catalog, name))
    return path
