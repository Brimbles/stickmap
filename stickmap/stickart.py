"""Illustration of a VKB Gladiator NXT EVO stick (grip, gimbal boot and base), drawn with cairo.

Coordinates are normalised to the drawing box: x 0..1 across gw, y 0..1 down gh. The right stick is
drawn with the trigger on the left (the front) and the thumb hats on the right; the left stick is a
mirror image. Control positions match chart.ANCHOR, so leader lines land on the controls.
"""
import math
import cairo

# plastic colours: (dark, mid, light)
PLASTIC = ((0.10, 0.105, 0.12), (0.20, 0.21, 0.24), (0.34, 0.36, 0.40))
METAL = ((0.30, 0.31, 0.34), (0.55, 0.57, 0.60), (0.80, 0.82, 0.85))
RED = ((0.55, 0.06, 0.05), (0.85, 0.14, 0.10), (1.0, 0.45, 0.38))
RUBBER = (0.075, 0.08, 0.09)

# the grip outline (right stick), smoothed with Catmull-Rom curves
GRIP = [(0.40, 0.030), (0.52, 0.004), (0.66, 0.008), (0.80, 0.050), (0.86, 0.120), (0.85, 0.200),
        (0.80, 0.300), (0.76, 0.400), (0.72, 0.490), (0.68, 0.570), (0.62, 0.635), (0.40, 0.640),
        (0.33, 0.600), (0.28, 0.520), (0.24, 0.430), (0.21, 0.340), (0.215, 0.250), (0.24, 0.160),
        (0.29, 0.085)]
# rubber palm panel on the back of the grip (seen through the thumb side)
PALM = [(0.60, 0.200), (0.74, 0.190), (0.76, 0.250), (0.70, 0.500), (0.64, 0.590), (0.52, 0.600),
        (0.56, 0.450), (0.60, 0.330)]


def _smooth(cr, P, pts, k=0.18):
    cr.move_to(*P(*pts[0]))
    n = len(pts)
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        c1 = (p1[0] + (p2[0] - p0[0]) * k, p1[1] + (p2[1] - p0[1]) * k)
        c2 = (p2[0] - (p3[0] - p1[0]) * k, p2[1] - (p3[1] - p1[1]) * k)
        cr.curve_to(*P(*c1), *P(*c2), *P(*p2))
    cr.close_path()


def _poly(cr, P, pts):
    cr.move_to(*P(*pts[0]))
    for p in pts[1:]:
        cr.line_to(*P(*p))
    cr.close_path()


def _lin(P, x0, y0, x1, y1, stops):
    a, b = P(x0, y0), P(x1, y1)
    g = cairo.LinearGradient(a[0], a[1], b[0], b[1])
    for off, c in stops:
        g.add_color_stop_rgba(off, *c, 1) if len(c) == 3 else g.add_color_stop_rgba(off, *c)
    return g


def _rad(cx, cy, r, inner, outer, hx=-0.35, hy=-0.35):
    g = cairo.RadialGradient(cx + hx * r, cy + hy * r, r * 0.1, cx, cy, r)
    g.add_color_stop_rgb(0, *inner)
    g.add_color_stop_rgb(1, *outer)
    return g


def _glow(cr, cx, cy, r, col):
    g = cairo.RadialGradient(cx, cy, r * 0.4, cx, cy, r * 2.4)
    g.add_color_stop_rgba(0, *col, 0.75)
    g.add_color_stop_rgba(1, *col, 0.0)
    cr.arc(cx, cy, r * 2.4, 0, 2 * math.pi)
    cr.set_source(g)
    cr.fill()


def draw_stick(cr, gx, gy, gw, gh, side, theme, lit=()):
    """Draw the stick. `lit` is a set of control-group ids (A1, TRIG, ...) to show as pressed.
    Returns P(x, y) mapping normalised coordinates to the page."""
    mirror = side == 'L'

    def P(x, y):
        return gx + (1 - x if mirror else x) * gw, gy + y * gh

    def R(r):  # radius in normalised width units
        return r * gw

    lw = max(0.8, gw * 0.006)
    live = theme['live']
    outline = theme.get('artline', (0.02, 0.02, 0.03))
    cr.save()
    cr.set_line_join(cairo.LINE_JOIN_ROUND)

    # ---------------------------------------------------------------- shadow under the base
    cx, cy = P(0.5, 0.985)
    cr.save()
    cr.translate(cx, cy)
    cr.scale(gw * 0.50, gh * 0.012)
    g = cairo.RadialGradient(0, 0, 0, 0, 0, 1)
    g.add_color_stop_rgba(0, 0, 0, 0, 0.45)
    g.add_color_stop_rgba(1, 0, 0, 0, 0)
    cr.arc(0, 0, 1, 0, 2 * math.pi)
    cr.set_source(g)
    cr.fill()
    cr.restore()

    # ---------------------------------------------------------------- base
    top = [(0.10, 0.800), (0.88, 0.785), (0.96, 0.860), (0.04, 0.880)]
    front = [(0.04, 0.880), (0.96, 0.860), (0.96, 0.950), (0.04, 0.975)]
    _poly(cr, P, front)
    cr.set_source(_lin(P, 0, 0.87, 0, 0.975, [(0, PLASTIC[1]), (1, PLASTIC[0])]))
    cr.fill_preserve()
    cr.set_source_rgb(*outline)
    cr.set_line_width(lw)
    cr.stroke()
    _poly(cr, P, top)
    cr.set_source(_lin(P, 0.1, 0.79, 0.9, 0.87, [(0, PLASTIC[2]), (0.6, PLASTIC[1]), (1, PLASTIC[1])]))
    cr.fill_preserve()
    cr.set_source_rgb(*outline)
    cr.stroke()
    # top-edge highlight
    cr.move_to(*P(0.04, 0.880))
    cr.line_to(*P(0.96, 0.860))
    cr.set_source_rgba(1, 1, 1, 0.18)
    cr.set_line_width(lw * 1.4)
    cr.stroke()
    # VKB-style mounting screws
    for x, y in ((0.13, 0.81), (0.85, 0.797)):
        cr.arc(*P(x, y), R(0.012), 0, 2 * math.pi)
        cr.set_source_rgb(*METAL[0])
        cr.fill()

    # F1-F3 buttons on the top face (front of the base)
    fl = 'F' in lit
    for i, x in enumerate((0.25, 0.36, 0.47)):
        bx, by = P(x, 0.845 - i * 0.002)
        if fl:
            _glow(cr, bx, by, R(0.035), live)
        cr.save()
        cr.translate(bx, by)
        cr.scale(1, 0.55)
        cr.arc(0, 0, R(0.04), 0, 2 * math.pi)
        cr.set_source_rgb(*PLASTIC[0])
        cr.fill()
        cr.arc(0, -R(0.012), R(0.032), 0, 2 * math.pi)
        cr.set_source(_rad(0, -R(0.012), R(0.032), live if fl else PLASTIC[2], live if fl else PLASTIC[1]))
        cr.fill()
        cr.restore()

    # E1 / E2 encoders and the T1 wheel on the front face (thumb side)
    el = 'ENC' in lit
    for x in (0.62, 0.75, 0.88):
        wx, wy = P(x, 0.915)
        ww, wh = R(0.055), gh * 0.045
        if el:
            _glow(cr, wx, wy, R(0.05), live)
        rrect = (wx - ww / 2, wy - wh / 2, ww, wh)
        cr.rectangle(*rrect)
        cr.set_source_rgb(*RUBBER)
        cr.fill()
        cr.rectangle(*rrect)
        cr.set_source(_lin(P, 0, 0.89, 0, 0.94, [(0, live if el else METAL[1]), (0.5, live if el else METAL[2]),
                                                  (1, live if el else METAL[0])]))
        cr.fill()
        cr.set_source_rgba(0, 0, 0, 0.45)
        cr.set_line_width(max(0.6, lw * 0.6))
        for k in range(1, 7):
            yy = wy - wh / 2 + wh * k / 7
            cr.move_to(wx - ww / 2, yy)
            cr.line_to(wx + ww / 2, yy)
        cr.stroke()

    # ---------------------------------------------------------------- gimbal boot (rubber bellows)
    boot = [(0.36, 0.800), (0.64, 0.795), (0.60, 0.700), (0.40, 0.700)]
    _poly(cr, P, boot)
    cr.set_source(_lin(P, 0.36, 0, 0.64, 0, [(0, RUBBER), (0.45, (0.16, 0.17, 0.19)), (1, RUBBER)]))
    cr.fill()
    cr.set_line_width(lw)
    for k in range(1, 6):
        t = k / 6
        y = 0.70 + 0.10 * t
        x0 = 0.40 - 0.04 * t
        x1 = 0.60 + 0.04 * t
        cr.move_to(*P(x0, y))
        cr.line_to(*P(x1, y - 0.004 * t))
        cr.set_source_rgba(0, 0, 0, 0.6)
        cr.stroke()
        cr.move_to(*P(x0 + 0.01, y - 0.006))
        cr.line_to(*P(x1 - 0.01, y - 0.006 - 0.004 * t))
        cr.set_source_rgba(1, 1, 1, 0.07)
        cr.stroke()
    # shaft and collar
    cr.rectangle(*P(0.455, 0.625), R(0.09) * (-1 if mirror else 1), gh * 0.08)
    cr.set_source(_lin(P, 0.455, 0, 0.545, 0, [(0, METAL[0]), (0.4, METAL[2]), (1, METAL[0])]))
    cr.fill()
    ax_l = 'AX' in lit
    cx, cy = P(0.5, 0.700)
    cr.save()
    cr.translate(cx, cy)
    cr.scale(1, 0.35)
    cr.arc(0, 0, R(0.11), 0, 2 * math.pi)
    cr.set_source_rgb(*(live if ax_l else PLASTIC[1]))
    cr.fill_preserve()
    cr.set_source_rgb(*outline)
    cr.set_line_width(lw)
    cr.stroke()
    cr.restore()

    # ---------------------------------------------------------------- main trigger (behind the grip)
    tl = 'TRIG' in lit
    trig = [(0.245, 0.280), (0.150, 0.305), (0.105, 0.345), (0.110, 0.385), (0.150, 0.372),
            (0.205, 0.355), (0.235, 0.345)]
    if tl:
        _glow(cr, *P(0.15, 0.34), R(0.07), live)
    _smooth(cr, P, trig, 0.12)
    cr.set_source(_lin(P, 0.1, 0.3, 0.25, 0.37, [(0, live if tl else METAL[2]), (1, live if tl else METAL[0])]))
    cr.fill_preserve()
    cr.set_source_rgb(*outline)
    cr.set_line_width(lw)
    cr.stroke()

    # D1 pinky lever
    dl = 'D1' in lit
    lever = [(0.300, 0.475), (0.220, 0.490), (0.195, 0.520), (0.215, 0.530), (0.290, 0.515)]
    if dl:
        _glow(cr, *P(0.24, 0.505), R(0.06), live)
    _smooth(cr, P, lever, 0.12)
    cr.set_source(_lin(P, 0.2, 0.48, 0.3, 0.53, [(0, live if dl else PLASTIC[2]), (1, live if dl else PLASTIC[0])]))
    cr.fill_preserve()
    cr.set_source_rgb(*outline)
    cr.stroke()

    # ---------------------------------------------------------------- grip body
    _smooth(cr, P, GRIP)
    cr.set_source(_lin(P, 0.20, 0, 0.86, 0, [(0, PLASTIC[0]), (0.25, PLASTIC[2]), (0.45, PLASTIC[1]),
                                              (0.85, PLASTIC[0]), (1, (0.06, 0.06, 0.07))]))
    cr.fill_preserve()
    cr.save()
    cr.clip_preserve()
    # soft top light
    cr.set_source(_lin(P, 0, 0, 0, 0.64, [(0, (1, 1, 1, 0.10)), (0.35, (1, 1, 1, 0.0)), (1, (0, 0, 0, 0.25))]))
    cr.fill_preserve()
    cr.restore()
    cr.set_source_rgb(*outline)
    cr.set_line_width(lw * 1.2)
    cr.stroke()

    # head / body seam
    cr.move_to(*P(0.23, 0.175))
    cr.curve_to(*P(0.40, 0.205), *P(0.62, 0.205), *P(0.85, 0.175))
    cr.set_source_rgba(0, 0, 0, 0.55)
    cr.set_line_width(lw)
    cr.stroke()
    cr.move_to(*P(0.235, 0.182))
    cr.curve_to(*P(0.40, 0.212), *P(0.62, 0.212), *P(0.85, 0.182))
    cr.set_source_rgba(1, 1, 1, 0.08)
    cr.stroke()

    # rubber palm panel with a fine texture
    _smooth(cr, P, PALM, 0.15)
    cr.set_source_rgb(*RUBBER)
    cr.fill_preserve()
    cr.save()
    cr.clip()
    cr.set_line_width(max(0.5, lw * 0.5))
    cr.set_source_rgba(1, 1, 1, 0.06)
    step = 0.018
    k = -1.0
    while k < 1.0:
        cr.move_to(*P(0.45 + k, 0.18))
        cr.line_to(*P(0.85 + k, 0.62))
        k += step
    cr.stroke()
    cr.restore()

    # ---------------------------------------------------------------- controls on the grip
    def hat(gid, x, y, r, ways):
        on = gid in lit
        cx, cy = P(x, y)
        rr = R(r)
        if on:
            _glow(cr, cx, cy, rr, live)
        # collar
        cr.arc(cx, cy, rr * 1.18, 0, 2 * math.pi)
        cr.set_source_rgb(*RUBBER)
        cr.fill()
        # cap
        if ways == 8:
            cr.new_path()
            for i in range(8):
                a = math.pi / 8 + i * math.pi / 4
                cr.line_to(cx + math.cos(a) * rr, cy + math.sin(a) * rr)
            cr.close_path()
        else:
            cr.arc(cx, cy, rr, 0, 2 * math.pi)
        cr.set_source(_rad(cx, cy, rr, live if on else METAL[2], live if on else METAL[0]))
        cr.fill_preserve()
        cr.set_source_rgb(*outline)
        cr.set_line_width(lw * 0.8)
        cr.stroke()
        # direction chevrons
        cr.set_source_rgba(0, 0, 0, 0.6)
        for i in range(ways):
            a = i * 2 * math.pi / ways - math.pi / 2
            ux, uy = math.cos(a), math.sin(a)
            tx, ty = cx + ux * rr * 0.78, cy + uy * rr * 0.78
            s = rr * (0.16 if ways == 8 else 0.22)
            cr.move_to(tx, ty)
            cr.line_to(tx - ux * s * 1.4 - uy * s, ty - uy * s * 1.4 + ux * s)
            cr.line_to(tx - ux * s * 1.4 + uy * s, ty - uy * s * 1.4 - ux * s)
            cr.close_path()
            cr.fill()
        # push centre
        cr.arc(cx, cy, rr * 0.28, 0, 2 * math.pi)
        cr.set_source(_rad(cx, cy, rr * 0.28, METAL[2], METAL[0], 0.3, 0.3))
        cr.fill()

    def button(gid, x, y, r, colour):
        on = gid in lit
        cx, cy = P(x, y)
        rr = R(r)
        if on:
            _glow(cr, cx, cy, rr, live)
        cr.arc(cx, cy, rr * 1.25, 0, 2 * math.pi)
        cr.set_source_rgb(*RUBBER)
        cr.fill()
        cr.arc(cx, cy, rr, 0, 2 * math.pi)
        cr.set_source(_rad(cx, cy, rr, live if on else colour[2], live if on else colour[0]))
        cr.fill_preserve()
        cr.set_source_rgb(*outline)
        cr.set_line_width(lw * 0.8)
        cr.stroke()

    # rapid trigger: a red two-way rocker on the front of the head
    rl = 'RT' in lit
    if rl:
        _glow(cr, *P(0.29, 0.21), R(0.05), live)
    rt = [(0.330, 0.175), (0.260, 0.180), (0.225, 0.205), (0.230, 0.240), (0.265, 0.245), (0.330, 0.235)]
    _smooth(cr, P, rt, 0.1)
    cr.set_source(_lin(P, 0.22, 0.18, 0.33, 0.24, [(0, live if rl else RED[2]), (1, live if rl else RED[0])]))
    cr.fill_preserve()
    cr.set_source_rgb(*outline)
    cr.set_line_width(lw * 0.8)
    cr.stroke()
    cr.move_to(*P(0.235, 0.212))
    cr.line_to(*P(0.320, 0.207))
    cr.set_source_rgba(0, 0, 0, 0.45)
    cr.stroke()

    button('B1', 0.40, 0.100, 0.040, PLASTIC)
    button('A2', 0.50, 0.200, 0.042, RED)
    hat('A1', 0.55, 0.075, 0.062, 8)
    hat('A4', 0.76, 0.130, 0.050, 4)
    hat('A3', 0.73, 0.270, 0.058, 4)
    hat('C1', 0.70, 0.410, 0.052, 4)

    cr.restore()
    return P
