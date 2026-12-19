"""Test flight: a small space sandbox driven by the *Star Citizen actions* your sticks produce,
so you can check every mapping without starting the game."""
import math, random, time
from collections import deque
import numpy as np
import cairo
from .sc import CAT_COLORS
from .model import SIDE_NAME, BUTTON_LABEL

GUN_PREFIX = ('v_attack', 'v_weapon_preset_fire', 'v_weapon_preset_attack', 'v_weapon_trigger')
OPMODES = ['Guns', 'Missiles', 'Scanning', 'Mining', 'Salvage', 'Quantum']


def rot(axis, ang):
    axis = axis / (np.linalg.norm(axis) or 1)
    x, y, z = axis
    c, s = math.cos(ang), math.sin(ang)
    C = 1 - c
    return np.array([[c + x * x * C, x * y * C - z * s, x * z * C + y * s],
                     [y * x * C + z * s, c + y * y * C, y * z * C - x * s],
                     [z * x * C - y * s, z * y * C + x * s, c + z * z * C]])


def ortho(R):
    u, _, vt = np.linalg.svd(R)
    return u @ vt


class Game:
    def __init__(self, engine, cat):
        self.en, self.cat = engine, cat
        self.inbox = deque(maxlen=200)
        engine.sim.listeners.append(lambda e, kind, t: self.inbox.append((e, kind, t)))
        self.physbox = deque(maxlen=50)
        engine.listeners.append(self.physbox.append)
        self.log = deque(maxlen=9)
        self.last_phys = ''
        self.rng = random.Random(7)
        self.reset()

    # ------------------------------------------------------------- world
    def reset(self):
        r = self.rng
        self.pos = np.zeros(3)
        self.vel = np.zeros(3)
        self.R = np.eye(3)  # columns: right, up, forward (world)
        self.decoupled = False
        self.nav = False
        self.gear = False
        self.lights = False
        self.third = False
        self.limiter = 1.0
        self.opmode = 0
        self.ready = True
        self.score = 0
        self.stars = [self._unit(r) for _ in range(700)]
        self.rocks = []
        for _ in range(70):
            p = np.array([r.uniform(-3500, 3500), r.uniform(-1500, 1500), r.uniform(300, 6000)])
            self.rocks.append({'p': p, 'r': r.uniform(15, 140), 'shade': r.uniform(0.35, 0.6)})
        self.gates = []
        p = np.array([0.0, 0.0, 400.0])
        d = np.array([0.0, 0.0, 1.0])
        for i in range(12):
            d = rot(np.array([r.uniform(-1, 1), r.uniform(-1, 1), 0.0]), r.uniform(0.2, 0.5)) @ d
            p = p + d * r.uniform(450, 700)
            self.gates.append({'p': p.copy(), 'n': d.copy(), 'r': 70.0})
        self.gate_i = 0
        self.drones = [self._drone(i) for i in range(4)]
        self.target = 0
        self.bolts, self.missiles, self.flares, self.booms = [], [], [], []
        self.gun_cd = 0.0
        self.t = 0.0

    def _unit(self, r):
        v = np.array([r.gauss(0, 1), r.gauss(0, 1), r.gauss(0, 1)])
        return v / np.linalg.norm(v)

    def _drone(self, i):
        r = self.rng
        return {'c': np.array([r.uniform(-800, 800), r.uniform(-300, 300), r.uniform(900, 2500)]),
                'rad': r.uniform(80, 220), 'ph': r.uniform(0, 6.28), 'w': r.uniform(0.15, 0.4), 'hp': 3,
                'p': np.zeros(3)}

    # ------------------------------------------------------------- input
    def _say(self, text, cat='Misc', kind=''):
        self.log.appendleft([text, cat, time.monotonic(), kind])

    def _action(self, e, kind):
        a = e['a']
        lab = self.cat.label(e['m'], e['a'])
        c = self.cat.get(e['m'], e['a'])['cat']
        if kind == 'end':
            return
        self._say(lab, c, 'fire' if kind == 'fire' else 'press')
        if a == 'v_ifcs_vector_decoupling_toggle':
            self.decoupled = not self.decoupled
        elif a.startswith('v_master_mode'):
            self.nav = (not self.nav) if a.startswith('v_master_mode_cycle') else a.endswith('nav')
        elif a == 'v_flightready':
            self.ready = not self.ready
        elif a == 'v_toggle_landing_system':
            self.gear = not self.gear
        elif a == 'v_lights':
            self.lights = not self.lights
        elif a == 'v_view_cycle_fwd':
            self.third = not self.third
        elif a.startswith('v_target_cycle') or a in ('v_target_lock_selected', 'v_target_under_reticle'):
            alive = [i for i, d in enumerate(self.drones) if d['hp'] > 0]
            if alive:
                if 'back' in a:
                    self.target = alive[(alive.index(self.target) - 1) % len(alive)] if self.target in alive else alive[0]
                elif 'reset' in a or 'under_reticle' in a:
                    self.target = min(alive, key=lambda i: np.linalg.norm(self.drones[i]['p'] - self.pos))
                else:
                    self.target = alive[(alive.index(self.target) + 1) % len(alive)] if self.target in alive else alive[0]
        elif a in ('v_weapon_toggle_launch_missile', 'v_weapon_launch_missile'):
            self.missiles.append({'p': self.pos + self.R[:, 1] * -4, 'v': self.vel + self.R[:, 2] * 120,
                                  't': self.target, 'life': 8.0})
        elif a in ('v_weapon_countermeasure_decoy_launch', 'v_weapon_countermeasure_noise_launch'):
            for _ in range(6):
                self.flares.append({'p': self.pos.copy(), 'v': self.vel + self._unit(self.rng) * 40 - self.R[:, 2] * 30,
                                    'life': 3.0})
        elif a.startswith('v_ifcs_speed_limiter') or a.startswith('v_accel_range'):
            up = ('up' in a or 'increment' in a or 'increase' in a)
            self.limiter = max(0.1, min(1.0, self.limiter + (0.1 if up else -0.1)))
        elif a == 'v_operator_mode_cycle_forward':
            self.opmode = (self.opmode + 1) % len(OPMODES)
        elif a in ('v_toggle_mining_mode', 'v_set_mining_mode'):
            self.opmode = 3
        elif a in ('v_toggle_salvage_mode', 'v_set_salvage_mode'):
            self.opmode = 4
        elif a == 'v_toggle_qdrive_engagement':
            self.opmode = 5

    # ------------------------------------------------------------- update
    def update(self, dt):
        dt = min(dt, 0.05)
        self.t += dt
        while self.inbox:
            e, kind, _ = self.inbox.popleft()
            self._action(e, kind)
        while self.physbox:
            ev = self.physbox.popleft()
            if ev[0] == 'phys' and ev[3]:
                self.last_phys = '%s · %s' % (SIDE_NAME[ev[1]], BUTTON_LABEL.get(ev[2], ev[2]))
            elif ev[0] == 'unknown':
                self.last_phys = '%s · unmapped input %s' % (SIDE_NAME[ev[1]], ev[2])
        S = self.en.sim
        hb = lambda *n: 1.0 if S.is_held(*n) else 0.0  # noqa
        pitch = S.value('v_pitch') + hb('v_pitch_up') - hb('v_pitch_down')
        yaw = S.value('v_yaw') + hb('v_yaw_right') - hb('v_yaw_left')
        roll = S.value('v_roll') + hb('v_roll_right') - hb('v_roll_left')
        fwd = -S.value('v_strafe_longitudinal') + hb('v_strafe_forward') - hb('v_strafe_back')
        lat = S.value('v_strafe_lateral') + hb('v_strafe_right') - hb('v_strafe_left')
        vert = S.value('v_strafe_vertical') + hb('v_strafe_up') - hb('v_strafe_down')
        self.inputs = dict(pitch=pitch, yaw=yaw, roll=roll, fwd=fwd, lat=lat, vert=vert)
        boost = S.is_held('v_afterburner', 'v_boost')
        brake = S.is_held('v_space_brake', 'v_brake')
        if not self.ready:
            pitch = yaw = roll = fwd = lat = vert = 0.0
        k = 1.4 if boost else 1.0
        R = self.R
        R = R @ rot(np.array([1.0, 0, 0]), -pitch * 1.3 * k * dt)
        R = R @ rot(np.array([0, 1.0, 0]), yaw * 0.9 * k * dt)
        R = R @ rot(np.array([0, 0, 1.0]), -roll * 2.2 * k * dt)
        self.R = ortho(R)
        vmax = (1200.0 if self.nav else 240.0) * self.limiter * (1.6 if boost else 1.0)
        acc = (90.0 if not self.nav else 300.0) * (2.0 if boost else 1.0)
        cmd = self.R @ np.array([lat, vert, fwd])
        if brake:
            self.vel *= math.exp(-2.5 * dt)
        elif self.decoupled:
            self.vel += cmd * acc * dt
            sp = np.linalg.norm(self.vel)
            if sp > vmax:
                self.vel *= vmax / sp
        else:
            tgt = cmd * vmax
            dv = tgt - self.vel
            n = np.linalg.norm(dv)
            step = acc * 1.5 * dt
            self.vel = tgt if n < step else self.vel + dv / n * step
        self.pos = self.pos + self.vel * dt
        # guns
        self.gun_cd -= dt
        firing = any(a.startswith(GUN_PREFIX) for a in S.held)
        if firing and self.gun_cd <= 0:
            self.gun_cd = 0.09
            for sx in (-6, 6):
                self.bolts.append({'p': self.pos + self.R[:, 0] * sx - self.R[:, 1] * 2,
                                   'v': self.vel + self.R[:, 2] * 1600, 'life': 1.4})
        # drones
        for d in self.drones:
            if d['hp'] <= 0:
                d['respawn'] = d.get('respawn', 3.0) - dt
                if d['respawn'] <= 0:
                    d.update(self._drone(0))
                    d.pop('respawn', None)
                continue
            d['ph'] += d['w'] * dt
            d['p'] = d['c'] + np.array([math.cos(d['ph']) * d['rad'], math.sin(d['ph'] * 1.7) * d['rad'] * 0.4,
                                        math.sin(d['ph']) * d['rad']])
        for b in self.bolts:
            b['p'] = b['p'] + b['v'] * dt
            b['life'] -= dt
            for d in self.drones:
                if d['hp'] > 0 and np.linalg.norm(b['p'] - d['p']) < 22:
                    b['life'] = 0
                    self._hit(d, 1)
        self.bolts = [b for b in self.bolts if b['life'] > 0]
        for m in self.missiles:
            m['life'] -= dt
            d = self.drones[m['t']] if m['t'] < len(self.drones) else None
            if d is not None and d['hp'] > 0:
                to = d['p'] - m['p']
                dist = np.linalg.norm(to)
                m['v'] = m['v'] * 0.96 + to / (dist or 1) * 32
                if dist < 30:
                    m['life'] = 0
                    self._hit(d, 3)
            m['p'] = m['p'] + m['v'] * dt
        self.missiles = [m for m in self.missiles if m['life'] > 0]
        for f in self.flares:
            f['p'] = f['p'] + f['v'] * dt
            f['life'] -= dt
        self.flares = [f for f in self.flares if f['life'] > 0]
        for b in self.booms:
            b['t'] += dt
        self.booms = [b for b in self.booms if b['t'] < 1.2]
        # gates
        g = self.gates[self.gate_i % len(self.gates)]
        rel = self.pos - g['p']
        if abs(rel @ g['n']) < 15 and np.linalg.norm(rel - (rel @ g['n']) * g['n']) < g['r']:
            self.score += 1
            self.gate_i += 1
            self._say('Gate %d cleared!' % self.score, 'Flight', 'fire')

    def _hit(self, d, dmg):
        d['hp'] -= dmg
        if d['hp'] <= 0:
            self.booms.append({'p': d['p'].copy(), 't': 0.0})
            self._say('Drone destroyed', 'Combat', 'fire')

    # ------------------------------------------------------------- draw
    def _cam(self):
        R = self.R
        if self.en.sim.is_held('v_view_look_behind'):
            R = R @ rot(np.array([0, 1.0, 0]), math.pi)
        p = self.pos
        if self.third:
            p = p - R[:, 2] * 45 + R[:, 1] * 12
        return p, R

    def _proj(self, P, cp, R, W, H, f):
        d = R.T @ (P - cp)
        if d[2] < 1:
            return None
        return W / 2 + f * d[0] / d[2], H / 2 - f * d[1] / d[2], d[2]

    def draw(self, cr, W, H, connected=True):
        cr.set_source_rgb(0.02, 0.025, 0.04)
        cr.paint()
        f = W * 0.75
        cp, R = self._cam()
        # stars
        cr.set_source_rgb(0.85, 0.88, 1.0)
        for s in self.stars:
            d = R.T @ s
            if d[2] > 0.05:
                x, y = W / 2 + f * d[0] / d[2], H / 2 - f * d[1] / d[2]
                if 0 <= x < W and 0 <= y < H:
                    cr.rectangle(x, y, 1.6, 1.6)
        cr.fill()
        items = []
        for rk in self.rocks:
            q = self._proj(rk['p'], cp, R, W, H, f)
            if q:
                items.append((q[2], 'rock', rk, q))
        for i, g in enumerate(self.gates):
            if i < self.gate_i or i > self.gate_i + 3:
                continue
            q = self._proj(g['p'], cp, R, W, H, f)
            if q:
                items.append((q[2], 'gate', (i, g), q))
        for i, d in enumerate(self.drones):
            if d['hp'] > 0:
                q = self._proj(d['p'], cp, R, W, H, f)
                if q:
                    items.append((q[2], 'drone', (i, d), q))
        items.sort(key=lambda it: -it[0])
        for z, kind, obj, (x, y, _) in items:
            if kind == 'rock':
                r = f * obj['r'] / z
                if r < 0.6:
                    continue
                lit = obj['shade'] + (0.35 if self.lights and z < 700 else 0)
                g = cairo.RadialGradient(x - r * 0.35, y - r * 0.35, r * 0.1, x, y, r)
                g.add_color_stop_rgb(0, lit * 0.95, lit * 0.85, lit * 0.75)
                g.add_color_stop_rgb(1, lit * 0.25, lit * 0.22, lit * 0.2)
                cr.set_source(g)
                cr.arc(x, y, r, 0, 2 * math.pi)
                cr.fill()
            elif kind == 'gate':
                i, g = obj
                n = g['n']
                a = np.cross(n, [0, 1, 0])
                if np.linalg.norm(a) < 1e-3:
                    a = np.array([1.0, 0, 0])
                a /= np.linalg.norm(a)
                b = np.cross(n, a)
                pts = [self._proj(g['p'] + (a * math.cos(t) + b * math.sin(t)) * g['r'], cp, R, W, H, f)
                       for t in np.linspace(0, 2 * math.pi, 40)]
                cur = i == self.gate_i
                cr.set_source_rgba(0.3, 1.0, 0.6, 0.95) if cur else cr.set_source_rgba(0.3, 0.7, 1.0, 0.45)
                cr.set_line_width(max(1.5, f * 6 / z) if cur else max(1, f * 3 / z))
                started = False
                for q in pts:
                    if q is None:
                        started = False
                        continue
                    if started:
                        cr.line_to(q[0], q[1])
                    else:
                        cr.move_to(q[0], q[1])
                        started = True
                cr.stroke()
            elif kind == 'drone':
                i, d = obj
                r = max(3, f * 14 / z)
                cr.set_source_rgb(0.95, 0.35, 0.3)
                cr.move_to(x - r, y)
                cr.line_to(x, y - r * 0.6)
                cr.line_to(x + r, y)
                cr.line_to(x, y + r * 0.6)
                cr.close_path()
                cr.fill()
                if i == self.target:
                    s = max(12, r * 1.6)
                    cr.set_source_rgb(1.0, 0.75, 0.2)
                    cr.set_line_width(1.5)
                    for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                        cr.move_to(x + sx * s, y + sy * s * 0.5)
                        cr.line_to(x + sx * s, y + sy * s)
                        cr.line_to(x + sx * s * 0.5, y + sy * s)
                    cr.stroke()
                    cr.move_to(x + s + 4, y - s)
                    cr.show_text('%.0f m' % np.linalg.norm(d['p'] - self.pos))
        # projectiles & effects
        cr.set_line_width(2.5)
        for b in self.bolts:
            q1 = self._proj(b['p'], cp, R, W, H, f)
            q2 = self._proj(b['p'] - b['v'] * 0.012, cp, R, W, H, f)
            if q1 and q2:
                cr.set_source_rgb(0.4, 1.0, 0.9)
                cr.move_to(q1[0], q1[1])
                cr.line_to(q2[0], q2[1])
                cr.stroke()
        for m in self.missiles:
            q = self._proj(m['p'], cp, R, W, H, f)
            if q:
                cr.set_source_rgb(1.0, 0.85, 0.4)
                cr.arc(q[0], q[1], max(2, f * 2 / q[2]), 0, 6.3)
                cr.fill()
        for fl in self.flares:
            q = self._proj(fl['p'], cp, R, W, H, f)
            if q:
                cr.set_source_rgba(1.0, 0.6, 0.2, min(1, fl['life']))
                cr.arc(q[0], q[1], max(2, f * 3 / q[2]), 0, 6.3)
                cr.fill()
        for b in self.booms:
            q = self._proj(b['p'], cp, R, W, H, f)
            if q:
                r = f * (20 + 160 * b['t']) / q[2]
                cr.set_source_rgba(1.0, 0.6, 0.2, max(0, 1 - b['t'] / 1.2))
                cr.arc(q[0], q[1], r, 0, 6.3)
                cr.fill()
        if self.third:
            self._draw_ship(cr, cp, R, W, H, f)
        self._hud(cr, W, H, f, cp, R, connected)

    def _draw_ship(self, cr, cp, R, W, H, f):
        S = self.R
        pts = {'n': S @ np.array([0, 0, 14.0]), 'l': S @ np.array([-10, 0, -8.0]), 'r': S @ np.array([10, 0, -8.0]),
               't': S @ np.array([0, 4, -6.0]), 'b': S @ np.array([0, -2, -8.0])}
        P = {k: self._proj(self.pos + v, cp, R, W, H, f) for k, v in pts.items()}
        if any(v is None for v in P.values()):
            return
        cr.set_source_rgb(0.75, 0.8, 0.9)
        cr.set_line_width(1.5)
        for a, b in (('n', 'l'), ('n', 'r'), ('l', 'r'), ('n', 't'), ('l', 't'), ('r', 't'), ('l', 'b'), ('r', 'b'),
                     ('n', 'b')):
            cr.move_to(P[a][0], P[a][1])
            cr.line_to(P[b][0], P[b][1])
        cr.stroke()
        if self.en.sim.is_held('v_afterburner', 'v_boost'):
            q = self._proj(self.pos - S[:, 2] * 14, cp, R, W, H, f)
            if q:
                cr.set_source_rgba(0.4, 0.7, 1.0, 0.8)
                cr.arc(q[0], q[1], 6, 0, 6.3)
                cr.fill()

    def _text(self, cr, x, y, s, size=13, color=(0.85, 0.9, 1.0), bold=False):
        cr.select_font_face('Sans', cairo.FONT_SLANT_NORMAL,
                            cairo.FONT_WEIGHT_BOLD if bold else cairo.FONT_WEIGHT_NORMAL)
        cr.set_font_size(size)
        cr.set_source_rgb(*color)
        cr.move_to(x, y)
        cr.show_text(s)

    def _hud(self, cr, W, H, f, cp, R, connected):
        hud = (0.45, 1.0, 0.75)
        cx, cy = W / 2, H / 2
        cr.set_source_rgba(*hud, 0.8)
        cr.set_line_width(1.5)
        for a, b in (((-18, 0), (-6, 0)), ((6, 0), (18, 0)), ((0, -18), (0, -6)), ((0, 6), (0, 18))):
            cr.move_to(cx + a[0], cy + a[1])
            cr.line_to(cx + b[0], cy + b[1])
        cr.stroke()
        sp = np.linalg.norm(self.vel)
        if sp > 1:
            q = self._proj(self.pos + self.vel * 10, cp, R, W, H, f)
            if q:
                cr.arc(q[0], q[1], 7, 0, 6.3)
                cr.stroke()
        # gate arrow
        g = self.gates[self.gate_i % len(self.gates)]
        d = R.T @ (g['p'] - cp)
        if d[2] <= 1 or abs(f * d[0] / d[2]) > W / 2 or abs(f * d[1] / d[2]) > H / 2:
            ang = math.atan2(-d[1], d[0])
            ax, ay = cx + math.cos(ang) * min(W, H) * 0.32, cy + math.sin(ang) * min(W, H) * 0.32
            cr.set_source_rgba(0.3, 1.0, 0.6, 0.9)
            cr.arc(ax, ay, 8, 0, 6.3)
            cr.fill()
        s = 13 * max(0.8, min(1.4, W / 1400))
        flags = [('NAV' if self.nav else 'SCM', True), ('DECOUPLED' if self.decoupled else 'COUPLED', True),
                 ('GEAR', self.gear), ('LIGHTS', self.lights), ('BOOST', self.en.sim.is_held('v_afterburner', 'v_boost')),
                 ('BRAKE', self.en.sim.is_held('v_space_brake', 'v_brake')),
                 ('POWER ON' if self.ready else 'POWER OFF', self.ready), (OPMODES[self.opmode].upper(), True)]
        x = 20
        for t, on in flags:
            self._text(cr, x, 30, t, s, hud if on else (0.35, 0.4, 0.45), bold=True)
            cr.select_font_face('Sans', 0, 1)
            x += cr.text_extents(t).x_advance + 22
        self._text(cr, 20, 30 + s * 1.8, '%4.0f m/s   limiter %3.0f%%   gates %d' % (sp, self.limiter * 100, self.score),
                   s, hud)
        # axis gauges
        inp = getattr(self, 'inputs', {})
        y0 = H - 20 - 6 * s * 1.5
        for i, (k, lab) in enumerate((('pitch', 'Pitch'), ('yaw', 'Yaw'), ('roll', 'Roll'), ('fwd', 'Throttle'),
                                      ('lat', 'Strafe L/R'), ('vert', 'Strafe U/D'))):
            y = y0 + i * s * 1.5
            v = max(-1, min(1, inp.get(k, 0.0)))
            self._text(cr, 20, y + s * 0.4, lab, s * 0.9, (0.7, 0.75, 0.8))
            bx, bw = 20 + s * 6.5, s * 12
            cr.set_source_rgba(1, 1, 1, 0.12)
            cr.rectangle(bx, y - s * 0.2, bw, s * 0.6)
            cr.fill()
            cr.set_source_rgb(*hud)
            cr.rectangle(bx + bw / 2, y - s * 0.2, bw / 2 * v, s * 0.6)
            cr.fill()
        # action log
        now = time.monotonic()
        xr = W - 20
        y = 60
        if self.last_phys:
            self._text(cr, xr - self._w(cr, self.last_phys, s), y, self.last_phys, s, (0.7, 0.75, 0.85))
            y += s * 1.8
        for text, catg, t0, kind in list(self.log):
            a = max(0.0, 1 - (now - t0) / 6)
            if a <= 0:
                continue
            col = CAT_COLORS.get(catg, CAT_COLORS['Misc'])
            w = self._w(cr, text, s * 1.15, True)
            cr.set_source_rgba(0, 0, 0, 0.45 * a)
            cr.rectangle(xr - w - 10, y - s * 1.1, w + 16, s * 1.6)
            cr.fill()
            cr.select_font_face('Sans', 0, 1)
            cr.set_font_size(s * 1.15)
            cr.set_source_rgba(*col, a)
            cr.move_to(xr - w, y)
            cr.show_text(text)
            y += s * 1.9
        if not connected:
            msg = 'No VKB sticks found — plug them in'
            self._text(cr, cx - self._w(cr, msg, s * 1.6, True) / 2, cy - 60, msg, s * 1.6, (1, 0.5, 0.4), True)
        hint = 'R: reset  ·  fly through the green gates  ·  fire at the red drones'
        self._text(cr, cx - self._w(cr, hint, s * 0.9) / 2, H - 14, hint, s * 0.9, (0.5, 0.55, 0.6))

    @staticmethod
    def _w(cr, text, size, bold=False):
        cr.select_font_face('Sans', 0, 1 if bold else 0)
        cr.set_font_size(size)
        return cr.text_extents(text).x_advance
