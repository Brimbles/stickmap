"""A real photo of the Gladiator NXT EVO for the charts.

StickMap doesn't ship a photo (product photos are copyrighted). When you import a binding pack
that contains one, such as Sub's Curated Bindings, the photo is copied out of the pack into
~/.config/stickmap/stick.png and used from there. Without it, the charts use the drawing in
stickart.py.
"""
import base64, math, os, re, zipfile
import cairo

from .model import CONFIG_DIR

PHOTO_PATH = os.path.join(CONFIG_DIR, 'stick.png')

# Known photos, by pixel size: where each control group is on the picture (right stick, trigger
# facing left). The left stick uses the mirror image.
KNOWN = {
    (538, 615): {
        'A1': (168, 47), 'A4': (214, 42), 'A3': (203, 88), 'C1': (212, 197), 'B1': (97, 51),
        'A2': (163, 103), 'RT': (102, 151), 'TRIG': (140, 164), 'D1': (195, 316),
        'F': (374, 440), 'ENC': (424, 510), 'AX': (255, 385),
    },
}

_IMG = re.compile(rb'<image\b[^>]*?width="(\d+)px" height="(\d+)px"[^>]*?xlink:href="data:image/png;base64,([^"]+)"')


def _photos_in_svg(data):
    for m in _IMG.finditer(data):
        if (int(m.group(1)), int(m.group(2))) in KNOWN:
            yield base64.b64decode(m.group(3))


def extract_from(path):
    """Look for a known stick photo in the SVG charts of a binding pack (zip, folder or file).
    Saves it to PHOTO_PATH and returns True when one is found."""
    blobs = []
    if zipfile.is_zipfile(path):
        with zipfile.ZipFile(path) as z:
            for info in z.infolist():
                if info.filename.lower().endswith('.svg') and info.file_size < 100_000_000:
                    blobs.append(z.read(info))
    elif os.path.isdir(path):
        for root, _d, files in os.walk(path):
            for fn in files:
                if fn.lower().endswith('.svg'):
                    with open(os.path.join(root, fn), 'rb') as f:
                        blobs.append(f.read())
    elif path.lower().endswith('.svg'):
        with open(path, 'rb') as f:
            blobs.append(f.read())
    for data in blobs:
        for png in _photos_in_svg(data):
            os.makedirs(CONFIG_DIR, exist_ok=True)
            tmp = PHOTO_PATH + '.tmp'
            with open(tmp, 'wb') as f:
                f.write(png)
            os.replace(tmp, PHOTO_PATH)
            _cache.clear()
            return True
    return False


_cache = {}


def load():
    """(cairo surface, anchors in 0..1 photo coordinates), or None when there's no usable photo."""
    try:
        st = os.stat(PHOTO_PATH)
    except OSError:
        return None
    key = (st.st_size, st.st_mtime)
    if _cache.get('key') != key:
        _cache.clear()
        _cache['key'] = key
        try:
            surf = cairo.ImageSurface.create_from_png(PHOTO_PATH)
        except (cairo.Error, MemoryError):
            _cache['val'] = None
            return None
        size = (surf.get_width(), surf.get_height())
        anchors = KNOWN.get(size)
        _cache['val'] = (surf, {k: (x / size[0], y / size[1]) for k, (x, y) in anchors.items()}) if anchors else None
    return _cache['val']


def draw_photo(cr, photo, gx, gy, gw, gh, side, theme, lit=()):
    """Draw the photo fitted into the box (mirrored for the left stick), with a green glow on
    the pressed controls. Returns (P, anchors): P maps 0..1 photo coordinates to the page."""
    surf, anchors = photo
    iw, ih = surf.get_width(), surf.get_height()
    s = min(gw / iw, gh / ih)
    w, h = iw * s, ih * s
    x0, y0 = gx + (gw - w) / 2, gy
    mirror = side == 'L'

    def P(x, y):
        return x0 + (1 - x if mirror else x) * w, y0 + y * h

    cr.save()
    cr.translate(x0 + (w if mirror else 0), y0)
    cr.scale(-s if mirror else s, s)
    cr.set_source_surface(surf, 0, 0)
    cr.get_source().set_filter(cairo.FILTER_BEST)
    cr.paint()
    cr.restore()
    live = theme['live']
    for gid in lit:
        if gid not in anchors:
            continue
        cx, cy = P(*anchors[gid])
        r = max(8.0, w * 0.045)
        g = cairo.RadialGradient(cx, cy, 0, cx, cy, r)
        g.add_color_stop_rgba(0, *live, 0.85)
        g.add_color_stop_rgba(0.45, *live, 0.55)
        g.add_color_stop_rgba(1, *live, 0)
        cr.set_source(g)
        cr.arc(cx, cy, r, 0, 2 * math.pi)
        cr.fill()
        cr.arc(cx, cy, r * 0.45, 0, 2 * math.pi)
        cr.set_source_rgb(*live)
        cr.set_line_width(2)
        cr.stroke()
    return P, anchors
