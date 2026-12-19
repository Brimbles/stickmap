"""Binding charts drawn with cairo + pango: used on screen and for PDF/PNG export."""
import math, html, datetime
import cairo
import gi
gi.require_version('Pango', '1.0')
gi.require_version('PangoCairo', '1.0')
from gi.repository import Pango, PangoCairo
from .model import (SIDES, SIDE_NAME, GROUPS, BUTTON_LABEL, AXIS_LABEL, LAYERS, GESTURES,
                    slot, effective_layer, axis_cfg, short_label, BUTTON_IDS, AXIS_IDS)
from .sc import CAT_COLORS
from .stickart import draw_stick
from . import stickphoto

DARK = dict(bg=(0.07, 0.08, 0.10), panel=(0.10, 0.11, 0.14), box=(0.14, 0.16, 0.20), boxline=(0.27, 0.30, 0.37),
            text=(0.90, 0.92, 0.95), dim=(0.55, 0.58, 0.65), accent=(1.0, 0.66, 0.15), grip=(0.22, 0.24, 0.29),
            gripline=(0.40, 0.43, 0.50), live=(0.20, 0.90, 0.55), sel=(0.35, 0.65, 1.0), catk=1.0)
LIGHT = dict(bg=(1, 1, 1), panel=(0.97, 0.97, 0.98), box=(1, 1, 1), boxline=(0.70, 0.72, 0.76),
             text=(0.08, 0.09, 0.11), dim=(0.40, 0.42, 0.46), accent=(0.80, 0.42, 0.0), grip=(0.88, 0.89, 0.91),
             gripline=(0.55, 0.57, 0.62), live=(0.0, 0.6, 0.3), sel=(0.1, 0.4, 0.9), catk=0.72)

# control anchors on the grip drawing (right stick; left stick is mirrored)
ANCHOR = {'A1': (0.55, 0.075), 'A4': (0.76, 0.13), 'A3': (0.73, 0.27), 'C1': (0.70, 0.41), 'ENC': (0.75, 0.915),
          'B1': (0.40, 0.10), 'A2': (0.50, 0.20), 'RT': (0.25, 0.21), 'TRIG': (0.14, 0.355), 'D1': (0.23, 0.508),
          'F': (0.36, 0.845), 'AX': (0.50, 0.66)}
OUTER = ['A1', 'A4', 'A3', 'C1', 'ENC']
INNER = ['B1', 'A2', 'RT', 'TRIG', 'D1', 'F', 'AX']
GROUP = {g[0]: g for g in GROUPS}


def hexc(c):
    return '#%02x%02x%02x' % tuple(int(max(0, min(1, v)) * 255) for v in c)


def catcolor(cat, theme):
    c = CAT_COLORS.get(cat, CAT_COLORS['Misc'])
    k = theme['catk']
    return tuple(v * k for v in c)


def slot_lines(profile, cat, side, ctl, theme, mod_name='M'):
    """Markup lines describing everything bound to one control."""
    out = []
    for layer in LAYERS:
        if layer == 'mod' and effective_layer(profile, side, ctl, 'mod') != 'mod':
            continue
        for g in GESTURES:
            es = slot(profile, side, ctl, layer, g)
            if not es:
                continue
            seen = []
            for e in es:
                lab = cat.label(e['m'], e['a'])
                dt = (e.get('mode') or '').startswith('double_tap') or str(e.get('multitap') or '') == '2'
                k = (lab, dt)
                if k in seen:
                    continue
                seen.append(k)
                tags = ''
                if layer == 'mod':
                    tags += '[%s]' % mod_name
                if g == 'hold':
                    tags += '[H]'
                if dt:
                    tags += '[DT]'
                col = hexc(catcolor(cat.get(e['m'], e['a'])['cat'], theme))
                t = '<span foreground="%s" weight="bold">%s</span> ' % (hexc(theme['dim']), tags) if tags else ''
                out.append(t + '<span foreground="%s">%s</span>' % (col, html.escape(lab)))
    return out


def axis_lines(profile, cat, side, ax, theme):
    c = axis_cfg(profile, side, ax)
    if c.get('mouse'):
        return ['<span foreground="%s">Mouse %s (free look)</span>' % (hexc(catcolor('Camera', theme)),
                                                                     c['mouse'].get('axis', 'x').upper())]
    seen, out = [], []
    for e in c['actions']:
        lab = cat.label(e['m'], e['a'])
        if lab in seen:
            continue
        seen.append(lab)
        out.append('<span foreground="%s">%s</span>' % (hexc(catcolor(cat.get(e['m'], e['a'])['cat'], theme)),
                                                        html.escape(lab)))
    if c.get('invert') and out:
        out[-1] += ' <span foreground="%s">(inverted)</span>' % hexc(theme['dim'])
    return out


class Text:
    def __init__(self, cr):
        self.cr = cr
        self.layout = PangoCairo.create_layout(cr)

    def layout_for(self, markup, size, width=None, bold=False, family='Sans'):
        lo = PangoCairo.create_layout(self.cr)
        fd = Pango.FontDescription.from_string('%s %s%.2f' % (family, 'Bold ' if bold else '', size))
        lo.set_font_description(fd)
        if width:
            lo.set_width(int(width * Pango.SCALE))
            lo.set_wrap(Pango.WrapMode.WORD_CHAR)
        lo.set_markup(markup, -1)
        return lo

    def size(self, lo):
        w, h = lo.get_pixel_size()
        return w, h

    def draw(self, lo, x, y, color=None):
        if color:
            self.cr.set_source_rgb(*color)
        self.cr.move_to(x, y)
        PangoCairo.show_layout(self.cr, lo)


def rrect(cr, x, y, w, h, r):
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    cr.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    cr.close_path()


def draw_grip(cr, gx, gy, gw, gh, side, theme):
    def P(x, y):
        if side == 'L':
            x = 1 - x
        return gx + x * gw, gy + y * gh
    cr.save()
    # base
    bx0, by0 = P(0.12, 0.76)
    bx1, by1 = P(0.88, 0.98)
    rrect(cr, min(bx0, bx1), by0, abs(bx1 - bx0), by1 - by0, gw * 0.06)
    cr.set_source_rgb(*theme['grip'])
    cr.fill_preserve()
    cr.set_source_rgb(*theme['gripline'])
    cr.set_line_width(max(1, gw * 0.008))
    cr.stroke()
    # shaft
    sx0, sy0 = P(0.44, 0.62)
    sx1, sy1 = P(0.56, 0.77)
    cr.rectangle(min(sx0, sx1), sy0, abs(sx1 - sx0), sy1 - sy0)
    cr.set_source_rgb(*theme['grip'])
    cr.fill_preserve()
    cr.set_source_rgb(*theme['gripline'])
    cr.stroke()
    # grip body
    pts = [(0.40, 0.03), (0.62, 0.0), (0.82, 0.06), (0.84, 0.20), (0.80, 0.34), (0.74, 0.46), (0.68, 0.58),
           (0.60, 0.63), (0.40, 0.63), (0.30, 0.58), (0.24, 0.46), (0.20, 0.34), (0.22, 0.18), (0.28, 0.07)]
    cr.move_to(*P(*pts[0]))
    n = len(pts)
    for i in range(n):
        p0, p1, p2 = pts[i - 1], pts[i], pts[(i + 1) % n]
        c1 = (p1[0] + (p2[0] - p0[0]) * 0.18, p1[1] + (p2[1] - p0[1]) * 0.18)
        p3 = pts[(i + 2) % n]
        c2 = (p2[0] - (p3[0] - p1[0]) * 0.18, p2[1] - (p3[1] - p1[1]) * 0.18)
        cr.curve_to(*P(*c1), *P(*c2), *P(*p2))
    cr.close_path()
    cr.set_source_rgb(*theme['grip'])
    cr.fill_preserve()
    cr.set_source_rgb(*theme['gripline'])
    cr.stroke()
    cr.restore()
    return P


def layout_panel(cr, x, y, w, h, side, profile, cat, theme, fs):
    """Measure boxes. Returns dict group -> (lines measured) and column heights."""
    T = Text(cr)
    colw = w * 0.355
    boxes = {}
    mod_ctl = profile.get('modifier', ['L', 'D1'])
    for gid, title, ctls, kind in GROUPS:
        rows = []
        for c in ctls:
            if kind == 'axis':
                lines = axis_lines(profile, cat, side, c, theme)
                lab = AXIS_LABEL[c]
            else:
                lines = slot_lines(profile, cat, side, c, theme)
                lab = short_label(c) if len(ctls) > 1 else ''
                if [side, c] == list(mod_ctl):
                    lines = ['<span foreground="%s" weight="bold">MODIFIER [M]</span>' % hexc(theme['accent'])] + lines
            rows.append((c, lab, lines))
        boxes[gid] = (title, rows)
    meas = {}
    pad = fs * 0.55
    for gid, (title, rows) in boxes.items():
        hl = T.layout_for(html.escape(title), fs * 1.05, bold=True)
        hh = T.size(hl)[1]
        tot = pad + hh + pad * 0.4
        mrows = []
        lls = {c: T.layout_for(html.escape(lab), fs, bold=True) for c, lab, _ in rows if lab}
        labw = max([T.size(lo)[0] for lo in lls.values()] + [0]) + fs * 0.7
        stacked = labw > (colw - 2 * pad) * 0.3
        for c, lab, lines in rows:
            ll = lls.get(c)
            body = '\n'.join(lines) if lines else '<span foreground="%s">—</span>' % hexc(theme['dim'])
            indent = 0 if (stacked or not lab) else labw
            bl = T.layout_for(body, fs, width=colw - 2 * pad - indent)
            lh = T.size(ll)[1] if ll else 0
            rh = (lh + T.size(bl)[1]) if (stacked and ll) else max(T.size(bl)[1], lh)
            mrows.append((c, ll, bl, rh, indent, lh if stacked else 0))
            tot += rh + fs * 0.35
        tot += pad * 0.6
        meas[gid] = (hl, mrows, tot)
    return meas, colw


def panel_needs(cr, w, side, profile, cat, theme, fs):
    """Height a panel needs at a fixed font size."""
    meas, _ = layout_panel(cr, 0, 0, w, 0, side, profile, cat, theme, fs)
    gap = fs * 0.7
    cols = [sum(meas[g][2] for g in c) + gap * (len(c) - 1) for c in (OUTER, INNER)]
    return max(cols) + fs * 5 + 24


def draw_panel(cr, x, y, w, h, side, profile, cat, theme=DARK, live=None, sel=None, hover=None, fs=None):
    """Draw one stick. Returns hotspots [(x,y,w,h, side, gid, ctl_or_None)].
    fs=None: shrink the text until everything fits in h. Otherwise use that font size."""
    hot = []
    cr.save()
    rrect(cr, x, y, w, h, 14)
    cr.set_source_rgb(*theme['panel'])
    cr.fill()
    T = Text(cr)
    title = T.layout_for(SIDE_NAME[side].upper(), max(10, min(w * 0.022, 26)), bold=True)
    T.draw(title, x + 16, y + 10, theme['accent'])
    top = y + 14 + T.size(title)[1]
    avail = h - (top - y) - 10
    if fs is not None:
        meas, colw = layout_panel(cr, x, y, w, h, side, profile, cat, theme, fs)
    else:
        # find a font size where both columns fit
        fs = max(5.0, w * 0.0125)
        for _ in range(30):
            meas, colw = layout_panel(cr, x, y, w, h, side, profile, cat, theme, fs)
            gap = fs * 0.7
            hO = sum(meas[g][2] for g in OUTER) + gap * (len(OUTER) - 1)
            hI = sum(meas[g][2] for g in INNER) + gap * (len(INNER) - 1)
            if max(hO, hI) <= avail or fs <= 5.0:
                break
            fs *= 0.93
    margin = w * 0.015
    if side == 'R':
        xin, xout = x + margin, x + w - margin - colw
    else:
        xin, xout = x + w - margin - colw, x + margin
    gx, gw = x + w * 0.5 - w * 0.13, w * 0.26
    gy, gh = top + avail * 0.03, min(avail * 0.9, gw * 3.4)
    down = (live or {}).get('down', {}).get(side, set())
    lit = {g[0] for g in GROUPS if any(c in down for c in g[2])}
    photo = stickphoto.load()
    if photo:
        gap = w - 2 * margin - 2 * colw
        pw = max(w * 0.26, gap * 1.3)  # the photo's corners are empty, so its edges can tuck under the boxes
        shift = pw * 0.07 * (1 if side == 'R' else -1)  # the grip sits left of the photo's centre
        P, anchors = stickphoto.draw_photo(cr, photo, x + (w - pw) / 2 + shift, top + avail * 0.02, pw, avail * 0.96,
                                           side, theme, lit)
    else:
        P, anchors = draw_stick(cr, gx, gy, gw, gh, side, theme, lit), ANCHOR
    pad = fs * 0.55

    for col, xcol in ((OUTER, xout), (INNER, xin)):
        tot = sum(meas[g][2] for g in col)
        gap = min(fs * 2.0, max(fs * 0.5, (avail - tot) / max(1, len(col) - 1)))
        yy = top
        for gid in col:
            hl, mrows, bh = meas[gid]
            ctls = GROUP[gid][2]
            is_live = any(c in down for c in ctls)
            is_sel = sel and sel[0] == side and sel[1] == gid
            is_hover = hover and hover[0] == side and hover[1] == gid
            # leader line
            ax, ay = P(*anchors[gid])
            ex = xcol + colw if xcol < ax else xcol
            ey = yy + min(bh / 2, fs * 2)
            cr.set_source_rgba(*theme['gripline'], 0.9)
            cr.set_line_width(1.2)
            cr.move_to(ex, ey)
            midx = ex + (ax - ex) * 0.35
            cr.line_to(midx, ey)
            cr.line_to(ax, ay)
            cr.stroke()
            cr.arc(ax, ay, max(2, gw * 0.012), 0, 2 * math.pi)
            cr.set_source_rgb(*(theme['live'] if is_live else theme['accent']))
            cr.fill()
            # box
            rrect(cr, xcol, yy, colw, bh, 8)
            cr.set_source_rgb(*theme['box'])
            cr.fill_preserve()
            if is_live:
                cr.set_source_rgb(*theme['live'])
                cr.set_line_width(2.5)
            elif is_sel:
                cr.set_source_rgb(*theme['sel'])
                cr.set_line_width(2.5)
            elif is_hover:
                cr.set_source_rgba(*theme['sel'], 0.6)
                cr.set_line_width(1.5)
            else:
                cr.set_source_rgb(*theme['boxline'])
                cr.set_line_width(1)
            cr.stroke()
            hot.append((xcol, yy, colw, bh, side, gid, None))
            T.draw(hl, xcol + pad, yy + pad, theme['accent'])
            ry = yy + pad + T.size(hl)[1] + pad * 0.4
            for c, ll, bl, rh, labw, lh in mrows:
                if c in down:
                    cr.rectangle(xcol + 2, ry - fs * 0.15, colw - 4, rh + fs * 0.3)
                    cr.set_source_rgba(*theme['live'], 0.22)
                    cr.fill()
                if sel and sel[0] == side and sel[2] == c:
                    cr.rectangle(xcol + 2, ry - fs * 0.15, colw - 4, rh + fs * 0.3)
                    cr.set_source_rgba(*theme['sel'], 0.18)
                    cr.fill()
                if ll:
                    T.draw(ll, xcol + pad, ry, theme['text'])
                if gid == 'AX' and live is not None:
                    v = live.get('axes', {}).get(side, {}).get(c, 0.0)
                    bw = (labw or colw * 0.3) - fs * 0.8
                    bx, by = (xcol + pad, ry + rh - fs * 0.25) if labw else (xcol + colw - pad - bw, ry + lh * 0.4)
                    cr.rectangle(bx, by, bw, fs * 0.22)
                    cr.set_source_rgba(*theme['dim'], 0.35)
                    cr.fill()
                    cr.rectangle(bx + bw / 2, by, bw / 2 * v, fs * 0.22)
                    cr.set_source_rgb(*theme['live'])
                    cr.fill()
                T.draw(bl, xcol + pad + labw, ry + lh, theme['text'])
                hot.append((xcol, ry - fs * 0.15, colw, rh + fs * 0.3, side, gid, c))
                ry += rh + fs * 0.35
            yy += bh + gap
    cr.restore()
    return hot


def draw_legend(cr, x, y, w, theme, fs):
    """Returns the height used."""
    T = Text(cr)
    parts = ['<span foreground="%s" weight="bold">[H]</span> Hold' % hexc(theme['accent']),
             '<span foreground="%s" weight="bold">[DT]</span> Double tap' % hexc(theme['accent']),
             '<span foreground="%s" weight="bold">[M]</span> With modifier held' % hexc(theme['accent'])]
    parts += ['<span foreground="%s">■ %s</span>' % (hexc(catcolor(k, theme)), k) for k in CAT_COLORS]
    lo = T.layout_for('    '.join(parts), fs, width=w - 30)
    lo.set_alignment(Pango.Alignment.CENTER)
    T.draw(lo, x + 15, y, theme['text'])
    return T.size(lo)[1]


def draw_overview(cr, W, H, profile, cat, theme=DARK, live=None, sel=None, hover=None, header=True, sides=SIDES,
                  fs=None):
    """Both (or one) stick panels. fs=None fits the page; a number gives fixed-size text.
    Returns (hotspots, height_needed)."""
    cr.set_source_rgb(*theme['bg'])
    cr.paint()
    T = Text(cr)
    top = 8
    hfs = max(7, min(W * 0.0085, 13)) if fs else max(7, W * 0.0085)
    if header:
        t = T.layout_for('<b>%s</b>   <span foreground="%s">Dual VKB Gladiator NXT EVO · Star Citizen</span>'
                         % (html.escape(profile.get('name', 'StickMap')), hexc(theme['dim'])), hfs * 1.6, width=W - 36)
        T.draw(t, 18, top, theme['text'])
        top += T.size(t)[1] + 6
        top += draw_legend(cr, 0, top, W, theme, hfs) + hfs * 0.8
    hot = []
    gap = 12
    pw = (W - (len(sides) + 1) * gap) / len(sides)
    ph = H - top - gap
    if fs:
        ph = max(ph, max(panel_needs(cr, pw, s, profile, cat, theme, fs) for s in sides))
    for i, side in enumerate(sides):
        hot += draw_panel(cr, gap + i * (pw + gap), top, pw, ph, side, profile, cat, theme, live, sel, hover, fs)
    return hot, top + ph + gap


# ------------------------------------------------------------------ detail table
def draw_table_page(cr, W, H, side, profile, cat, theme=LIGHT, start=0):
    """Full table of one stick. Returns index of next row (for pagination) or None."""
    cr.set_source_rgb(*theme['bg'])
    cr.paint()
    T = Text(cr)
    fs = W * 0.0135
    m = W * 0.05
    t = T.layout_for('<b>%s</b> — %s' % (SIDE_NAME[side], html.escape(profile.get('name', ''))), fs * 1.6)
    T.draw(t, m, m * 0.7, theme['text'])
    y = m * 0.7 + T.size(t)[1] + fs
    cols = [('Control', 0.20), ('Tap / press', 0.30), ('Hold [H]', 0.25), ('With modifier [M]', 0.25)]
    xs, x = [], m
    for _, f in cols:
        xs.append(x)
        x += (W - 2 * m) * f
    for (name, f), cx in zip(cols, xs):
        T.draw(T.layout_for('<b>%s</b>' % name, fs), cx, y, theme['accent'])
    y += fs * 1.8
    rows = []
    for gid, title, ctls, kind in GROUPS:
        for c in ctls:
            rows.append((gid, title, c, kind))
    i = start
    while i < len(rows):
        gid, title, c, kind = rows[i]
        if kind == 'axis':
            cells = ['<b>%s</b>' % html.escape(AXIS_LABEL[c]),
                     '\n'.join(axis_lines(profile, cat, side, c, theme)) or '—', '', '']
        else:
            def cell(layer, g, prefix=''):
                if layer == 'mod' and effective_layer(profile, side, c, 'mod') != 'mod':
                    return []
                tmp = {'binds': {side: {c: {layer: {g: slot(profile, side, c, layer, g)}}}}, 'modifier': []}
                ls = slot_lines(tmp, cat, side, c, theme, mod_name='')
                return [prefix + l.replace('[]', '').replace('[H]', '') for l in ls]
            mod = cell('mod', 'press') + cell('mod', 'hold', prefix='<b>[H]</b> ')
            lab = '<b>%s</b>' % html.escape(BUTTON_LABEL[c])
            if [side, c] == list(profile.get('modifier', [])):
                lab += '\n<span foreground="%s">MODIFIER</span>' % hexc(theme['accent'])
            cells = [lab, '\n'.join(cell('normal', 'press')) or '—', '\n'.join(cell('normal', 'hold')),
                     '\n'.join(mod)]
        los = [T.layout_for(cells[k], fs * 0.9, width=(W - 2 * m) * cols[k][1] - fs) for k in range(4)]
        rh = max(T.size(lo)[1] for lo in los) + fs * 0.6
        if y + rh > H - m:
            return i
        if i % 2 == 0:
            cr.rectangle(m - 4, y - fs * 0.3, W - 2 * m + 8, rh)
            cr.set_source_rgba(*theme['dim'], 0.08)
            cr.fill()
        for lo, cx in zip(los, xs):
            T.draw(lo, cx, y, theme['text'])
        y += rh
        i += 1
    return None


def export_pdf(path, profile, cat):
    A3 = (1190.55, 841.89)
    A4 = (595.28, 841.89)
    surf = cairo.PDFSurface(path, *A3)
    cr = cairo.Context(surf)
    draw_overview(cr, A3[0], A3[1], profile, cat, LIGHT)  # fits the page
    for side in SIDES:
        start = 0
        while start is not None:
            surf.show_page()
            surf.set_size(*A4)
            start = draw_table_page(cr, A4[0], A4[1], side, profile, cat, LIGHT, start)
    surf.finish()


def export_png(path, profile, cat, theme=DARK, size=(3840, 2160)):
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, *size)
    cr = cairo.Context(surf)
    draw_overview(cr, size[0], size[1], profile, cat, theme)
    surf.write_to_png(path)
