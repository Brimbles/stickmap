"""Physical controls of a VKB Gladiator NXT EVO and the StickMap profile format."""
import json, os, copy

SIDES = ('L', 'R')
SIDE_NAME = {'L': 'Left stick', 'R': 'Right stick'}

# id, label, default physical source ('btn', n) or ('hat', dir)
BUTTONS = [
    ('TRIG1', 'Main trigger · stage 1', ('btn', 1)),
    ('TRIG2', 'Main trigger · stage 2', ('btn', 2)),
    ('A2', 'A2 red button', ('btn', 3)),
    ('B1', 'B1 button', ('btn', 4)),
    ('D1', 'D1 pinky button', ('btn', 5)),
    ('A3_U', 'A3 up', ('btn', 6)), ('A3_R', 'A3 right', ('btn', 7)), ('A3_D', 'A3 down', ('btn', 8)),
    ('A3_L', 'A3 left', ('btn', 9)), ('A3_P', 'A3 push', ('btn', 10)),
    ('A4_U', 'A4 up', ('btn', 11)), ('A4_R', 'A4 right', ('btn', 12)), ('A4_D', 'A4 down', ('btn', 13)),
    ('A4_L', 'A4 left', ('btn', 14)), ('A4_P', 'A4 push', ('btn', 15)),
    ('C1_U', 'C1 up', ('btn', 16)), ('C1_R', 'C1 right', ('btn', 17)), ('C1_D', 'C1 down', ('btn', 18)),
    ('C1_L', 'C1 left', ('btn', 19)), ('C1_P', 'C1 push', ('btn', 20)),
    ('RT_U', 'Rapid trigger up', ('btn', 21)), ('RT_D', 'Rapid trigger down', ('btn', 22)),
    ('E2_U', 'E2 encoder up', ('btn', 23)), ('E2_D', 'E2 encoder down', ('btn', 24)),
    ('E1_U', 'E1 encoder up', ('btn', 25)), ('E1_D', 'E1 encoder down', ('btn', 26)),
    ('F1', 'F1 base button', ('btn', 27)), ('F2', 'F2 base button', ('btn', 28)), ('F3', 'F3 base button', ('btn', 29)),
    ('A1_U', 'A1 up', ('hat', 'U')), ('A1_R', 'A1 right', ('hat', 'R')),
    ('A1_D', 'A1 down', ('hat', 'D')), ('A1_L', 'A1 left', ('hat', 'L')),
]
BUTTON_IDS = [b[0] for b in BUTTONS]
BUTTON_LABEL = {b[0]: b[1] for b in BUTTONS}
DEFAULT_SOURCE = {b[0]: b[2] for b in BUTTONS}

# id, label, evdev ABS code name.  Output axis on the virtual stick uses the same code.
AXES = [
    ('X', 'Stick left / right', 'ABS_X'),
    ('Y', 'Stick forward / back', 'ABS_Y'),
    ('TWIST', 'Stick twist', 'ABS_RZ'),
    ('T1', 'T1 wheel (base)', 'ABS_Z'),
    ('A1X', 'A1 analog left / right', 'ABS_RX'),
    ('A1Y', 'A1 analog up / down', 'ABS_RY'),
]
AXIS_IDS = [a[0] for a in AXES]
AXIS_LABEL = {a[0]: a[1] for a in AXES}
AXIS_CODE = {a[0]: a[2] for a in AXES}
# Star Citizen joystick axis names for each virtual axis code
SC_AXIS = {'ABS_X': 'x', 'ABS_Y': 'y', 'ABS_Z': 'z', 'ABS_RX': 'rotx', 'ABS_RY': 'roty', 'ABS_RZ': 'rotz'}

# Groups as drawn on the chart / shown in the editor
GROUPS = [
    ('A1', 'A1 · 8-way hat', ['A1_U', 'A1_R', 'A1_D', 'A1_L'], 'hat'),
    ('A4', 'A4 · 4-way hat', ['A4_U', 'A4_R', 'A4_D', 'A4_L', 'A4_P'], 'hat'),
    ('A3', 'A3 · 4-way hat', ['A3_U', 'A3_R', 'A3_D', 'A3_L', 'A3_P'], 'hat'),
    ('C1', 'C1 · 4-way hat', ['C1_U', 'C1_R', 'C1_D', 'C1_L', 'C1_P'], 'hat'),
    ('B1', 'B1 · button', ['B1'], 'btn'),
    ('RT', 'Rapid trigger', ['RT_U', 'RT_D'], 'btn'),
    ('A2', 'A2 · red button', ['A2'], 'btn'),
    ('TRIG', 'Main trigger', ['TRIG1', 'TRIG2'], 'btn'),
    ('D1', 'D1 · pinky button', ['D1'], 'btn'),
    ('ENC', 'Base encoders', ['E1_U', 'E1_D', 'E2_U', 'E2_D'], 'btn'),
    ('F', 'Base buttons', ['F1', 'F2', 'F3'], 'btn'),
    ('AX', 'Axes', AXIS_IDS, 'axis'),
]
GROUP_OF = {}
for _g in GROUPS:
    for _c in _g[2]:
        GROUP_OF[_c] = _g[0]

SHORT = {'_U': '↑', '_R': '→', '_D': '↓', '_L': '←', '_P': '●'}


def short_label(ctl):
    """Compact label used inside chart boxes."""
    for suf, arrow in SHORT.items():
        if ctl.endswith(suf) and ctl[:2] in ('A1', 'A3', 'A4', 'C1'):
            return arrow
    return {'TRIG1': 'Stage 1', 'TRIG2': 'Stage 2', 'RT_U': 'Up', 'RT_D': 'Down',
            'E1_U': 'E1 ↑', 'E1_D': 'E1 ↓', 'E2_U': 'E2 ↑', 'E2_D': 'E2 ↓',
            'F1': 'F1', 'F2': 'F2', 'F3': 'F3', 'A2': '', 'B1': '', 'D1': ''}.get(ctl, ctl)


LAYERS = ('normal', 'mod')
GESTURES = ('press', 'hold')

CONFIG_DIR = os.path.join(os.path.expanduser('~'), '.config', 'stickmap')
PROFILE_PATH = os.path.join(CONFIG_DIR, 'profile.json')
IMPORTED_PATH = os.path.join(CONFIG_DIR, 'imported.json')  # copy of the last imported profile, for Reset


def empty_profile(name='StickMap'):
    return {
        'version': 1, 'name': name,
        'modifier': ['L', 'D1'],
        'hold_time': 0.5,
        'hw': {'L': {}, 'R': {}},
        'binds': {'L': {}, 'R': {}},
        'axes': {'L': {}, 'R': {}},
        'extra': [],
    }


def source_of(profile, side, ctl):
    s = profile.get('hw', {}).get(side, {}).get(ctl)
    return tuple(s) if s else DEFAULT_SOURCE[ctl]


def slot(profile, side, ctl, layer, gesture, create=False):
    b = profile['binds'].setdefault(side, {})
    if create:
        return b.setdefault(ctl, {}).setdefault(layer, {}).setdefault(gesture, [])
    return b.get(ctl, {}).get(layer, {}).get(gesture, [])


def effective_layer(profile, side, ctl, layer):
    """Modifier layer falls back to normal when nothing is set there (like Gremlin's child mode)."""
    if layer == 'mod':
        if any(slot(profile, side, ctl, 'mod', g) for g in GESTURES):
            return 'mod'
        return 'normal'
    return 'normal'


def axis_cfg(profile, side, ax, create=False):
    a = profile['axes'].setdefault(side, {})
    if create:
        return a.setdefault(ax, {'actions': [], 'invert': False, 'deadzone': 0.0, 'curve': 0.0, 'mouse': None})
    return a.get(ax) or {'actions': [], 'invert': False, 'deadzone': 0.0, 'curve': 0.0, 'mouse': None}


VBUTTONS_PER_DEVICE = 79


def _key(entries):
    return tuple(sorted((e['m'], e['a'], e.get('mode') or '', str(e.get('multitap') or '')) for e in entries))


def allocate(profile):
    """Deterministically assign virtual buttons. Returns {(side,ctl,layer,gesture): (vside, n)}.
    Each side's controls go to that side's virtual stick; overflow spills to the other one.
    Slots with exactly the same action list share one virtual button (one binding in the game)."""
    alloc = {}
    used = {'L': 0, 'R': 0}
    shared = {}
    for side in SIDES:
        for ctl in BUTTON_IDS:
            for layer in LAYERS:
                for g in GESTURES:
                    es = slot(profile, side, ctl, layer, g)
                    if not es:
                        continue
                    k = _key(es)
                    if k in shared:
                        alloc[(side, ctl, layer, g)] = shared[k]
                        continue
                    vs = side
                    if used[vs] >= VBUTTONS_PER_DEVICE:
                        vs = 'R' if side == 'L' else 'L'
                        if used[vs] >= VBUTTONS_PER_DEVICE:
                            continue
                    used[vs] += 1
                    alloc[(side, ctl, layer, g)] = shared[k] = (vs, used[vs])
    return alloc


def load_profile(path=PROFILE_PATH):
    with open(path) as f:
        p = json.load(f)
    base = empty_profile()
    base.update(p)
    return base


def save_profile(profile, path=PROFILE_PATH):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(profile, f, indent=1)
    os.replace(tmp, path)


def clone(profile):
    return copy.deepcopy(profile)
