"""Physical VKB sticks (evdev in) and virtual sticks/mouse (uinput out)."""
import evdev
from evdev import ecodes as E, AbsInfo, UInput
from .sc import VDEV

VKB_VENDOR = 0x231D
OUT_RANGE = 32767


def btn_number(code):
    """Linux key code of a HID joystick button -> 1-based button number (as Windows/Gremlin count)."""
    if 0x120 <= code <= 0x12F:
        return code - 0x120 + 1
    if 0x2C0 <= code <= 0x2FF:
        return code - 0x2C0 + 17
    return None


def btn_code(n):
    return 0x120 + n - 1 if n <= 16 else 0x2C0 + n - 17


def stick_side(dev):
    nm = (dev.name or '').strip()
    if nm.endswith(' L') or nm.endswith('L'):
        return 'L'
    if nm.endswith(' R') or nm.endswith('R'):
        return 'R'
    return {0x0201: 'L', 0x0200: 'R'}.get(dev.info.product)


def find_sticks():
    """Return {'L': InputDevice, 'R': InputDevice} for connected VKB joysticks."""
    found = {}
    for path in evdev.list_devices():
        try:
            d = evdev.InputDevice(path)
        except OSError:
            continue
        if d.info.vendor != VKB_VENDOR or E.EV_ABS not in d.capabilities():
            d.close()
            continue
        side = stick_side(d)
        if side and side not in found:
            found[side] = d
        else:
            d.close()
    return found


class AxisNorm:
    """Normalise one absolute axis to -1..1."""

    def __init__(self, info):
        self.lo, self.hi = info.min, info.max

    def __call__(self, v):
        span = (self.hi - self.lo) or 1
        return max(-1.0, min(1.0, (v - self.lo) * 2.0 / span - 1.0))


class VirtualStick:
    def __init__(self, side, nbuttons=80):
        v = VDEV[side]
        keys = [btn_code(n) for n in range(1, nbuttons + 1)]
        absinfo = AbsInfo(value=0, min=-OUT_RANGE, max=OUT_RANGE, fuzz=0, flat=0, resolution=0)
        # 8 axes like the real stick. (Wine treats a 6-axis device with many buttons as an Xbox pad.)
        axes = [(getattr(E, c), absinfo) for c in ('ABS_X', 'ABS_Y', 'ABS_Z', 'ABS_RX', 'ABS_RY', 'ABS_RZ',
                                                     'ABS_THROTTLE', 'ABS_RUDDER')]
        self.ui = UInput({E.EV_KEY: keys, E.EV_ABS: axes}, name=v['name'], vendor=v['vendor'],
                         product=v['product'], version=1, bustype=E.BUS_USB)

    def button(self, n, down):
        self.ui.write(E.EV_KEY, btn_code(n), 1 if down else 0)
        self.ui.syn()

    def axis(self, code_name, value):
        self.ui.write(E.EV_ABS, getattr(E, code_name), int(max(-1, min(1, value)) * OUT_RANGE))
        self.ui.syn()

    def close(self):
        self.ui.close()


class VirtualMouse:
    def __init__(self):
        self.ui = UInput({E.EV_KEY: [E.BTN_LEFT, E.BTN_RIGHT], E.EV_REL: [E.REL_X, E.REL_Y]},
                         name='StickMap Mouse', vendor=0x1209, product=0x0A03, version=1, bustype=E.BUS_USB)

    def move(self, dx, dy):
        if dx:
            self.ui.write(E.EV_REL, E.REL_X, dx)
        if dy:
            self.ui.write(E.EV_REL, E.REL_Y, dy)
        self.ui.syn()

    def close(self):
        self.ui.close()
