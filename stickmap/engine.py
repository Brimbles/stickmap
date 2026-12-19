"""The remapper: physical sticks -> gestures (tap/hold, modifier) -> virtual sticks.
Also simulates how Star Citizen will interpret the virtual buttons (activation modes),
which drives the live highlight and the test-flight game."""
import os, time, select, threading, heapq, itertools
from collections import deque
from evdev import ecodes as E
from . import hw
from .model import (SIDES, BUTTON_IDS, AXIS_IDS, AXIS_CODE, LAYERS, GESTURES, allocate, slot,
                    effective_layer, source_of, axis_cfg)

HAT_DIRS = ('U', 'R', 'D', 'L')
PULSE = 0.08


class Sim:
    """Emulates Star Citizen activation modes for the actions bound to each virtual button."""

    def __init__(self, catalog):
        self.cat = catalog
        self.bind = {}          # (vs, n) -> [entry]
        self.axis_bind = {}     # (side, ax) -> [entry]
        self.started = {}       # (vkey, idx) -> True while a continuous action is on
        self.held = {}          # action name -> count
        self.axis = {}          # action name -> value
        self.log = deque(maxlen=300)   # (t, m, a, kind)
        self.last_down = {}
        self.down_t = {}
        self.listeners = []

    def configure(self, profile, alloc):
        self.bind = {}
        for (side, ctl, layer, g), vk in alloc.items():
            lst = self.bind.setdefault(vk, [])
            for e in slot(profile, side, ctl, layer, g):
                if e not in lst:
                    lst.append(e)
        self.axis_bind = {(s, ax): axis_cfg(profile, s, ax)['actions'] for s in SIDES for ax in AXIS_IDS}
        self.started.clear()
        self.held.clear()

    def _params(self, e):
        mode = e.get('mode') or self.cat.get(e['m'], e['a']).get('mode') or 'press'
        if str(e.get('multitap') or '') == '2':
            mode = 'double_tap'
        p = self.cat.modes.get(mode)
        if not p:
            return {'onPress': 1, 'onRelease': 0, 'multiTap': 1, 'press': -1.0, 'release': -1.0, 'mode': mode}
        f = lambda k, d: float(p.get(k) if p.get(k) not in (None, '') else d)  # noqa
        return {'onPress': int(f('onPress', 1)), 'onRelease': int(f('onRelease', 0)), 'onHold': int(f('onHold', 0)),
                'multiTap': int(f('multiTap', 1)), 'press': f('pressTriggerThreshold', -1),
                'release': f('releaseTriggerThreshold', -1), 'mode': mode}

    def _emit(self, e, kind, t):
        self.log.append((t, e['m'], e['a'], kind))
        if kind == 'start':
            self.held[e['a']] = self.held.get(e['a'], 0) + 1
        elif kind == 'end':
            c = self.held.get(e['a'], 0) - 1
            if c <= 0:
                self.held.pop(e['a'], None)
            else:
                self.held[e['a']] = c
        for fn in self.listeners:
            fn(e, kind, t)

    def button(self, vk, down, t, schedule):
        es = self.bind.get(vk, [])
        if down:
            prev = self.last_down.get(vk, -9)
            self.last_down[vk] = t
            self.down_t[vk] = t
        for i, e in enumerate(es):
            p = self._params(e)
            k = (vk, i)
            if down:
                if p['multiTap'] >= 2:
                    if t - prev < 0.3:
                        self._emit(e, 'fire', t)
                    continue
                if p['onPress'] and p['press'] > 0:
                    def later(e=e, k=k, vk=vk, t0=t):
                        if self.down_t.get(vk) == t0:
                            self.started[k] = True
                            self._emit(e, 'start', time.monotonic())
                    schedule(t + p['press'], later)
                elif p['onPress']:
                    self.started[k] = True
                    self._emit(e, 'start', t)
            else:
                dt = t - self.down_t.get(vk, t)
                if self.started.pop(k, None):
                    self._emit(e, 'end', t)
                elif p['onRelease'] and not p['onPress'] and p['multiTap'] < 2:
                    if p['release'] <= 0 or dt <= p['release']:
                        self._emit(e, 'fire', t)
        if not down:
            self.down_t.pop(vk, None)

    def axis_value(self, side, ax, v):
        for e in self.axis_bind.get((side, ax), []):
            self.axis[e['a']] = v

    def value(self, *names):
        for n in names:
            if n in self.axis:
                return self.axis[n]
        return 0.0

    def is_held(self, *names):
        return any(n in self.held for n in names)


def shape(v, cfg):
    dz = float(cfg.get('deadzone') or 0)
    a = abs(v)
    if a < dz:
        a = 0.0
    elif dz:
        a = (a - dz) / (1 - dz)
    c = float(cfg.get('curve') or 0)
    a = (1 - c) * a + c * a ** 3
    v = a if v >= 0 else -a
    return -v if cfg.get('invert') else v


class Engine:
    def __init__(self, profile, catalog):
        self.cat = catalog
        self.sim = Sim(catalog)
        self.lock = threading.RLock()
        self.devs = {}
        self.norms = {}
        self.phys = {s: set() for s in SIDES}           # control ids currently down
        self.raw = {s: {ax: 0.0 for ax in AXIS_IDS} for s in SIDES}
        self.out = {s: {ax: 0.0 for ax in AXIS_IDS} for s in SIDES}
        self.hat = {s: (0, 0) for s in SIDES}
        self.active = {}
        self.vcount = {}
        self.timers, self._seq = [], itertools.count()
        self.output = False
        self.vsticks, self.vmouse = {}, None
        self.mouse_acc = [0.0, 0.0]
        self.listeners = []                   # fn(event) called from the engine thread
        self.learn_cb = None
        self.error = ''
        self.running = False
        self._rescan_at = 0
        self.wake_r, self.wake_w = os.pipe()
        self.set_profile(profile)

    # ---------------------------------------------------------------- config
    def set_profile(self, profile):
        with self.lock:
            self._release_all()
            self.profile = profile
            self.alloc = allocate(profile)
            self.src = {}
            for s in SIDES:
                for ctl in BUTTON_IDS:
                    self.src[(s,) + tuple(source_of(profile, s, ctl))] = ctl
            self.sim.configure(profile, self.alloc)
            # A hold whose actions all trigger on a single press/tap is sent as a short pulse;
            # otherwise the virtual button stays down while you keep holding.
            self.hold_pulse = {}
            for (s, ctl, layer, g), vk in self.alloc.items():
                if g == 'hold':
                    ps = [self.sim._params(e) for e in slot(profile, s, ctl, layer, g)]
                    self.hold_pulse[vk] = all(not (p['onPress'] and p['onRelease']) and p['press'] <= 0 for p in ps)
            for s in SIDES:
                for ax in AXIS_IDS:
                    self._axis(s, ax, self.raw[s][ax])

    def schedule(self, t, fn):
        heapq.heappush(self.timers, (t, next(self._seq), fn))
        self._wake()

    def _wake(self):
        try:
            os.write(self.wake_w, b'x')
        except OSError:
            pass

    # ---------------------------------------------------------------- output
    def set_output(self, on):
        with self.lock:
            if on == self.output:
                return True
            if on:
                try:
                    self.vsticks = {s: hw.VirtualStick(s) for s in SIDES}
                    self.vmouse = hw.VirtualMouse()
                except Exception as ex:  # noqa
                    self.error = 'Cannot create virtual joysticks: %s' % ex
                    for v in self.vsticks.values():
                        v.close()
                    self.vsticks = {}
                    return False
                self.output = True
                self._grab(True)
                for (vs, n), c in self.vcount.items():
                    if c > 0:
                        self.vsticks[vs].button(n, True)
                for s in SIDES:
                    for ax in AXIS_IDS:
                        self.vsticks[s].axis(AXIS_CODE[ax], self.out[s][ax])
            else:
                self._grab(False)
                for v in self.vsticks.values():
                    v.close()
                if self.vmouse:
                    self.vmouse.close()
                self.vsticks, self.vmouse = {}, None
                self.output = False
            self.error = ''
            return True

    def _grab(self, on):
        for d in self.devs.values():
            try:
                d.grab() if on else d.ungrab()
            except OSError:
                pass

    def _vbutton(self, vk, down, t):
        c = self.vcount.get(vk, 0) + (1 if down else -1)
        self.vcount[vk] = max(0, c)
        if down and c == 1 or not down and c == 0:
            if self.output and vk[0] in self.vsticks:
                self.vsticks[vk[0]].button(vk[1], down)
            self.sim.button(vk, down, t, self.schedule)

    def _release_all(self):
        t = time.monotonic()
        for vk, c in list(self.vcount.items()):
            if c > 0:
                self.vcount[vk] = 1
                self._vbutton(vk, False, t)
        self.active.clear()

    # ---------------------------------------------------------------- gestures
    def _event(self, ev):
        for fn in self.listeners:
            fn(ev)

    def _modifier_down(self):
        ms, mc = self.profile.get('modifier', ['L', 'D1'])
        return mc in self.phys.get(ms, ())

    def _control(self, side, ctl, down, t):
        self._event(('phys', side, ctl, down, self._modifier_down()))
        if down:
            self.phys[side].add(ctl)
        else:
            self.phys[side].discard(ctl)
        key = (side, ctl)
        if down:
            is_mod = [side, ctl] == list(self.profile.get('modifier', []))
            layer = 'mod' if (self._modifier_down() and not is_mod) else 'normal'
            layer = effective_layer(self.profile, side, ctl, layer)
            pv = self.alloc.get((side, ctl, layer, 'press'))
            hv = self.alloc.get((side, ctl, layer, 'hold'))
            if hv is None:
                st = {'kind': 'direct', 'pv': pv}
                if pv:
                    self._vbutton(pv, True, t)
            else:
                st = {'kind': 'pending', 'pv': pv, 'hv': hv, 't0': t}

                def fire(st=st):
                    if st['kind'] == 'pending' and self.active.get(key) is st:
                        now = time.monotonic()
                        self._vbutton(st['hv'], True, now)
                        if self.hold_pulse.get(st['hv']):
                            st['kind'] = 'held-pulse'
                            self.schedule(now + PULSE, lambda hv=st['hv']: self._vbutton(hv, False, time.monotonic()))
                        else:
                            st['kind'] = 'hold'
                self.schedule(t + float(self.profile.get('hold_time', 0.5)), fire)
            self.active[key] = st
        else:
            st = self.active.pop(key, None)
            if not st:
                return
            if st['kind'] == 'direct' and st['pv']:
                self._vbutton(st['pv'], False, t)
            elif st['kind'] == 'pending':
                st['kind'] = 'tapped'
                if st['pv']:
                    self._vbutton(st['pv'], True, t)
                    self.schedule(t + PULSE, lambda pv=st['pv']: self._vbutton(pv, False, time.monotonic()))
            elif st['kind'] == 'hold':
                self._vbutton(st['hv'], False, t)

    def _axis(self, side, ax, v):
        self.raw[side][ax] = v
        cfg = axis_cfg(self.profile, side, ax)
        o = shape(v, cfg)
        self.out[side][ax] = o
        if self.output and side in self.vsticks and not cfg.get('mouse'):
            self.vsticks[side].axis(AXIS_CODE[ax], o)
        self.sim.axis_value(side, ax, o)

    # ---------------------------------------------------------------- input
    def _open(self):
        found = hw.find_sticks()
        for s, d in found.items():
            if s in self.devs:
                d.close()
                continue
            self.devs[s] = d
            self.norms[s] = {}
            for code, info in d.capabilities().get(E.EV_ABS, []):
                self.norms[s][code] = hw.AxisNorm(info)
                if code not in (E.ABS_HAT0X, E.ABS_HAT0Y):
                    self._abs(s, code, info.value)
            if self.output:
                try:
                    d.grab()
                except OSError:
                    pass

    def _abs(self, side, code, value):
        if code in (E.ABS_HAT0X, E.ABS_HAT0Y):
            hx, hy = self.hat[side]
            if code == E.ABS_HAT0X:
                hx = value
            else:
                hy = value
            old = self._hatdirs(self.hat[side])
            self.hat[side] = (hx, hy)
            new = self._hatdirs((hx, hy))
            t = time.monotonic()
            for dname in HAT_DIRS:
                if (dname in old) != (dname in new):
                    self._source(side, ('hat', dname), dname in new, t)
            return
        name = E.ABS.get(code)
        if isinstance(name, list):
            name = name[0]
        for ax in AXIS_IDS:
            if AXIS_CODE[ax] == name:
                n = self.norms.get(side, {}).get(code)
                self._axis(side, ax, n(value) if n else 0.0)

    @staticmethod
    def _hatdirs(h):
        hx, hy = h
        s = set()
        if hy < 0:
            s.add('U')
        if hy > 0:
            s.add('D')
        if hx > 0:
            s.add('R')
        if hx < 0:
            s.add('L')
        return s

    def _source(self, side, src, down, t):
        if self.learn_cb and down:
            cb, self.learn_cb = self.learn_cb, None
            cb(side, list(src))
            return
        ctl = self.src.get((side,) + tuple(src))
        if ctl:
            self._control(side, ctl, down, t)
        elif down:
            self._event(('unknown', side, src, down))

    def _read(self, side, d):
        try:
            for ev in d.read():
                if ev.type == E.EV_KEY:
                    n = hw.btn_number(ev.code)
                    if n is not None and ev.value in (0, 1):
                        self._source(side, ('btn', n), ev.value == 1, time.monotonic())
                elif ev.type == E.EV_ABS:
                    self._abs(side, ev.code, ev.value)
        except OSError:
            self._lost(side)

    def _lost(self, side):
        d = self.devs.pop(side, None)
        if d:
            try:
                d.close()
            except OSError:
                pass
        t = time.monotonic()
        for ctl in list(self.phys[side]):
            self._control(side, ctl, False, t)

    def connected(self):
        return {s: (s in self.devs) for s in SIDES}

    # ---------------------------------------------------------------- loop
    def start(self):
        self.running = True
        self.thread = threading.Thread(target=self.run, daemon=True, name='stickmap-engine')
        self.thread.start()

    def stop(self):
        self.running = False
        self._wake()
        with self.lock:
            self.set_output(False)

    def run(self):
        last_mouse = time.monotonic()
        while self.running:
            now = time.monotonic()
            with self.lock:
                if len(self.devs) < 2 and now >= self._rescan_at:
                    self._open()
                    self._rescan_at = now + 2.0
                while self.timers and self.timers[0][0] <= now:
                    _, _, fn = heapq.heappop(self.timers)
                    fn()
                mouse_axes = [(s, ax, axis_cfg(self.profile, s, ax)['mouse']) for s in SIDES for ax in AXIS_IDS
                              if axis_cfg(self.profile, s, ax).get('mouse')]
            timeout = 0.5
            if self.timers:
                timeout = max(0.0, min(timeout, self.timers[0][0] - now))
            if mouse_axes and self.output:
                timeout = min(timeout, 1 / 120)
            fds = {d.fd: (s, d) for s, d in self.devs.items()}
            try:
                r, _, _ = select.select(list(fds) + [self.wake_r], [], [], timeout)
            except (OSError, ValueError):
                r = []
            with self.lock:
                for fd in r:
                    if fd == self.wake_r:
                        os.read(self.wake_r, 512)
                    elif fd in fds:
                        self._read(*fds[fd])
                now = time.monotonic()
                dt, last_mouse = now - last_mouse, now
                if mouse_axes and self.output and self.vmouse:
                    for s, ax, m in mouse_axes:
                        v = self.out[s][ax]
                        i = 0 if m.get('axis') == 'x' else 1
                        self.mouse_acc[i] += v * float(m.get('speed', 1500)) * dt
                    dx, dy = int(self.mouse_acc[0]), int(self.mouse_acc[1])
                    self.mouse_acc[0] -= dx
                    self.mouse_acc[1] -= dy
                    if dx or dy:
                        self.vmouse.move(dx, dy)
