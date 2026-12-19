"""StickMap GTK4 / libadwaita window."""
import os, json, signal, zipfile, tempfile, subprocess, time
from collections import deque
import xml.etree.ElementTree as ET
import gi
gi.require_version('Gtk', '4.0')
gi.require_version('Adw', '1')
gi.require_version('Graphene', '1.0')
from gi.repository import Gtk, Adw, GLib, Gio, Gdk, Graphene

from . import stickphoto
from . import model, sc, chart, gremlin, integrate
from .model import (SIDES, SIDE_NAME, GROUPS, GROUP_OF, BUTTON_LABEL, AXIS_LABEL, slot, axis_cfg, source_of)
from .engine import Engine
from .game import Game

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PROFILE = model.IMPORTED_PATH
STATE = os.path.join(model.CONFIG_DIR, 'state.json')
EXPORT_DIR = os.path.join(os.path.expanduser('~'), 'Documents', 'StickMap')
GROUP_INFO = {g[0]: g for g in GROUPS}

CSS = b"""
.chip { border-radius: 6px; padding: 1px 2px 1px 8px; background: alpha(@window_fg_color, 0.07); }
.chip label.cat { font-weight: 600; }
.chip button { min-height: 20px; min-width: 20px; padding: 0 4px; }
.slotname { font-size: 0.85em; opacity: 0.7; }
.hint { opacity: 0.65; }
.status-ok { color: #3ddc84; font-weight: 700; }
.status-bad { color: #ff6b5a; font-weight: 700; }
"""


def load_state():
    try:
        with open(STATE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_state(st):
    os.makedirs(model.CONFIG_DIR, exist_ok=True)
    with open(STATE, 'w') as f:
        json.dump(st, f)


def rgba(c):
    return '#%02x%02x%02x' % tuple(int(v * 255) for v in c)


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title='StickMap')
        self.set_default_size(1600, 980)
        self.state = load_state()
        self.cat, self.sc_dir = sc.load_catalog(self.state.get('sc_dir'))
        self.profile = self._load_profile()
        self.engine = Engine(self.profile, self.cat)
        self.game = Game(self.engine, self.cat)
        self.physq = deque(maxlen=100)
        self.engine.listeners.append(self.physq.append)
        self.sel = None          # (side, gid, ctl)
        self._scroll_to_sel = False
        self.hover = None
        self.hot = []
        self.popover = None
        self.learning = None

        prov = Gtk.CssProvider()
        prov.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), prov,
                                                  Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        self.toasts = Adw.ToastOverlay()
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        self.stack = Adw.ViewStack()
        sw = Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE)
        hb.set_title_widget(sw)
        self.status = Gtk.Label()
        hb.pack_start(self.status)
        box = Gtk.Box(spacing=8)
        box.append(Gtk.Label(label='Send to game'))
        self.out_switch = Gtk.Switch(valign=Gtk.Align.CENTER)
        self.out_switch.set_tooltip_text('Create the two virtual sticks Star Citizen uses, and hide the physical ones')
        box.append(self.out_switch)
        hb.pack_end(box)
        tv.add_top_bar(hb)
        tv.set_content(self.toasts)
        self.toasts.set_child(self.stack)
        self.set_content(tv)

        self._build_map_page()
        self._build_fly_page()
        self._build_setup_page()

        self.engine.start()
        other = integrate.running()
        want_out = self.state.get('output', True)
        if other:
            os.kill(other[0], signal.SIGTERM)
            time.sleep(0.3)
            want_out = True
        integrate.write_pid('gui')
        self._set_output(want_out)
        self.out_switch.connect('notify::active', lambda s, _p: self._set_output(s.get_active()))
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, self._on_sigusr1)
        self.add_tick_callback(self._tick)
        self.connect('close-request', self._on_close)
        self.select('R', 'A3', None)

    # ------------------------------------------------------------------ profile
    def _load_profile(self):
        for p in (model.PROFILE_PATH, DEFAULT_PROFILE):
            if os.path.exists(p):
                try:
                    return model.load_profile(p)
                except (OSError, ValueError):
                    pass
        return model.empty_profile()

    def changed(self, rebuild=True):
        """Profile was edited: apply to engine, save, redraw."""
        self.engine.set_profile(self.profile)
        model.save_profile(self.profile)
        self.chart_area.queue_draw()
        if rebuild:
            self._rebuild_editor()

    def toast(self, text, timeout=3):
        t = Adw.Toast.new(text)
        t.set_timeout(timeout)
        self.toasts.add_toast(t)

    # ------------------------------------------------------------------ output
    def _set_output(self, on):
        ok = self.engine.set_output(on)
        if on and not ok:
            self.toast(self.engine.error, 6)
        if self.out_switch.get_active() != self.engine.output:
            self.out_switch.set_active(self.engine.output)
        self.state['output'] = self.engine.output
        save_state(self.state)

    def _on_sigusr1(self):
        self._set_output(True)
        return True

    def _on_close(self, *_):
        out = self.engine.output
        self.engine.stop()
        integrate.clear_pid()
        if out and self.state.get('keep_running', True):
            integrate.spawn_background()
        return False

    # ------------------------------------------------------------------ tick
    def _tick(self, widget, clock):
        conn = self.engine.connected()
        txt = '  '.join('%s %s' % ('Left' if s == 'L' else 'Right', '✔' if conn[s] else '✘') for s in SIDES)
        self.status.set_label(txt)
        self.status.set_css_classes(['status-ok' if all(conn.values()) else 'status-bad'])
        page = self.stack.get_visible_child_name()
        while self.physq:
            ev = self.physq.popleft()
            if ev[0] == 'phys' and ev[3] and page == 'map' and not self.learning and \
                    not (self.popover and self.popover.get_visible()):
                side, ctl = ev[1], ev[2]
                if (side, GROUP_OF[ctl], ctl) != self.sel:
                    self.select(side, GROUP_OF[ctl], ctl)
            elif ev[0] == 'unknown' and page == 'map':
                self.toast('%s: input %s is not assigned to a control (use Re-detect)' % (SIDE_NAME[ev[1]], ev[2]))
        if page == 'map':
            self.chart_area.queue_draw()
        elif page == 'fly':
            now = clock.get_frame_time() / 1e6
            dt = now - getattr(self, '_last_frame', now)
            self._last_frame = now
            self.game.update(dt)
            self.fly_area.queue_draw()
        return True

    # ================================================================== MAP PAGE
    def _build_map_page(self):
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        bar = Gtk.Box(spacing=0, margin_top=6, margin_bottom=2, margin_start=10, css_classes=['linked'])
        self.view = self.state.get('view', 'auto')
        self.view_btns = {}
        first = None
        for key, lab in (('auto', 'Follow selection'), ('L', 'Left'), ('R', 'Right'), ('both', 'Both')):
            b = Gtk.ToggleButton(label=lab)
            if first:
                b.set_group(first)
            first = first or b
            b.set_active(key == self.view)
            b.connect('toggled', self._view_changed, key)
            bar.append(b)
            self.view_btns[key] = b
        left.append(bar)
        self.chart_area = Gtk.DrawingArea(hexpand=True, vexpand=True)
        self.chart_area.set_draw_func(self._draw_chart)
        click = Gtk.GestureClick()
        click.connect('pressed', self._chart_click)
        self.chart_area.add_controller(click)
        motion = Gtk.EventControllerMotion()
        motion.connect('motion', self._chart_motion)
        self.chart_area.add_controller(motion)
        self.chart_scroll = Gtk.ScrolledWindow(hexpand=True, vexpand=True,
                                               hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.chart_scroll.set_child(self.chart_area)
        left.append(self.chart_scroll)
        paned.set_start_child(left)
        paned.set_resize_start_child(True)
        self.editor_scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.editor_scroll.set_size_request(470, -1)
        paned.set_end_child(self.editor_scroll)
        paned.set_resize_end_child(False)
        paned.set_shrink_end_child(False)
        page = self.stack.add_titled(paned, 'map', 'Mappings')
        page.set_icon_name('input-gaming-symbolic')

    def _view_changed(self, btn, key):
        if btn.get_active():
            self.view = key
            self.state['view'] = key
            save_state(self.state)
            self.chart_area.queue_draw()

    def _sides(self, w):
        if self.view == 'both' or (self.view == 'auto' and w >= 2000):
            return SIDES
        if self.view in SIDES:
            return (self.view,)
        return ((self.sel[0] if self.sel else 'R'),)

    def _draw_chart(self, area, cr, w, h):
        live = {'down': {s: set(self.engine.phys[s]) for s in SIDES},
                'axes': {s: dict(self.engine.out[s]) for s in SIDES}}
        fs = max(9.5, min(13.0, w / 95))
        self.hot, need = chart.draw_overview(cr, w, h, self.profile, self.cat, chart.DARK, live=live, sel=self.sel,
                                             hover=self.hover, header=True, sides=self._sides(w), fs=fs)
        need = int(need)
        if need != area.get_content_height() and abs(need - h) > 2:
            GLib.idle_add(area.set_content_height, need)
        if self._scroll_to_sel:
            self._scroll_to_sel = False
            for hx, hy, hw, hh, side, gid, ctl in self.hot:
                if self.sel and (side, gid) == self.sel[:2] and ctl is None:
                    adj = self.chart_scroll.get_vadjustment()
                    view_h = adj.get_page_size()
                    if hy < adj.get_value() or hy + min(hh, view_h) > adj.get_value() + view_h:
                        GLib.idle_add(adj.set_value, max(0, hy - 40))
                    break

    def _hit(self, x, y):
        best = None
        for hx, hy, hw, hh, side, gid, ctl in self.hot:
            if hx <= x <= hx + hw and hy <= y <= hy + hh:
                if best is None or ctl is not None:
                    best = (side, gid, ctl)
        return best

    def _chart_click(self, g, n, x, y):
        h = self._hit(x, y)
        if h:
            self.select(*h, scroll=False)

    def _chart_motion(self, c, x, y):
        h = self._hit(x, y)
        self.hover = h

    def select(self, side, gid, ctl, scroll=True):
        self.sel = (side, gid, ctl)
        self._scroll_to_sel = scroll
        self._rebuild_editor()
        self.chart_area.queue_draw()

    # ------------------------------------------------------------------ editor
    def _rebuild_editor(self):
        if not self.sel:
            return
        side, gid, focus = self.sel
        _, title, ctls, kind = GROUP_INFO[gid]
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=14, margin_bottom=18,
                        margin_start=14, margin_end=14)
        hdr = Gtk.Label(xalign=0, wrap=True)
        hdr.set_markup('<span size="x-large" weight="bold">%s</span>\n<span>%s</span>' % (
            GLib.markup_escape_text(title), SIDE_NAME[side]))
        outer.append(hdr)
        hint = Gtk.Label(xalign=0, wrap=True, css_classes=['hint'])
        hint.set_label('Press any control on your sticks to jump to it. Hold = held longer than %.1fs. '
                       'Modifier = while the modifier button (%s %s) is held.' % (
                           self.profile.get('hold_time', 0.5), SIDE_NAME[self.profile['modifier'][0]],
                           BUTTON_LABEL[self.profile['modifier'][1]]))
        outer.append(hint)
        focus_widget = None
        for c in ctls:
            grp = Adw.PreferencesGroup()
            grp.set_title(AXIS_LABEL[c] if kind == 'axis' else BUTTON_LABEL[c])
            if kind != 'axis':
                src = source_of(self.profile, side, c)
                b = Gtk.Button(label='Re-detect', valign=Gtk.Align.CENTER, css_classes=['flat'])
                b.set_tooltip_text('Currently physical %s %s. Click, then press the real control.' % tuple(src))
                b.connect('clicked', self._learn, side, c)
                grp.set_header_suffix(b)
                if [side, c] == list(self.profile['modifier']):
                    grp.set_description('This is the MODIFIER button.')
                for layer, g, name in (('normal', 'press', 'Tap / press'), ('normal', 'hold', 'Hold  [H]'),
                                       ('mod', 'press', 'With modifier  [M]'), ('mod', 'hold', 'Modifier + hold  [M][H]')):
                    grp.add(self._slot_row(side, c, layer, g, name))
            else:
                grp.add(self._axis_rows(side, c))
            outer.append(grp)
            if c == focus:
                focus_widget = grp
        self.editor_scroll.set_child(outer)
        if focus_widget is not None:
            GLib.idle_add(self._scroll_to, focus_widget, outer)

    def _scroll_to(self, widget, outer):
        ok, pt = widget.compute_point(outer, Graphene.Point())
        if ok:
            self.editor_scroll.get_vadjustment().set_value(max(0, pt.y - 60))
        return False

    def _chip(self, e, on_remove, on_dt=None):
        x = self.cat.get(e['m'], e['a'])
        chip = Gtk.Box(spacing=4, css_classes=['chip'])
        lab = Gtk.Label(css_classes=['cat'], wrap=True, xalign=0, max_width_chars=34)
        lab.set_markup('<span foreground="%s">%s</span>' % (rgba(sc.CAT_COLORS.get(x['cat'], (1, 1, 1))),
                                                           GLib.markup_escape_text(self.cat.label(e['m'], e['a']))))
        lab.set_tooltip_text('%s\n%s · %s\n%s' % (self.cat.label(e['m'], e['a']), x['group'], e['a'], x.get('desc', '')))
        chip.append(lab)
        if on_dt:
            dt = Gtk.ToggleButton(label='DT', css_classes=['flat'])
            dt.set_tooltip_text('Double tap (handled by Star Citizen)')
            dt.set_active((e.get('mode') or '') == 'double_tap' or str(e.get('multitap') or '') == '2')
            dt.connect('toggled', on_dt)
            chip.append(dt)
        rm = Gtk.Button(icon_name='window-close-symbolic', css_classes=['flat'])
        rm.set_tooltip_text('Remove')
        rm.connect('clicked', lambda *_: on_remove())
        chip.append(rm)
        return chip

    def _slot_row(self, side, ctl, layer, g, name):
        row = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_top=6, margin_bottom=6,
                      margin_start=10, margin_end=10)
        top = Gtk.Box(spacing=6)
        top.append(Gtk.Label(label=name, xalign=0, hexpand=True, css_classes=['slotname']))
        add = Gtk.Button(icon_name='list-add-symbolic', css_classes=['flat'])
        add.set_tooltip_text('Add a Star Citizen action')
        add.connect('clicked', lambda b: self._pick_action(b, False, lambda e: self._add(side, ctl, layer, g, e)))
        top.append(add)
        row.append(top)
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2, column_spacing=4,
                           row_spacing=4, homogeneous=False)
        for i, e in enumerate(slot(self.profile, side, ctl, layer, g)):
            def rm(i=i):
                del slot(self.profile, side, ctl, layer, g)[i]
                self._cleanup(side, ctl)
                self.changed()

            def dt(btn, i=i):
                e2 = slot(self.profile, side, ctl, layer, g)[i]
                e2.pop('multitap', None)
                if btn.get_active():
                    e2['mode'] = 'double_tap'
                else:
                    e2.pop('mode', None)
                self.changed(rebuild=False)
            flow.append(self._chip(e, rm, dt))
        row.append(flow)
        return row

    def _add(self, side, ctl, layer, g, x):
        lst = slot(self.profile, side, ctl, layer, g, create=True)
        e = {'m': x['m'], 'a': x['a']}
        if e not in lst:
            lst.append(e)
        dups = sc.duplicates(self.profile).get((x['m'], x['a']))
        if dups and len(dups) > 1:
            self.toast('Note: "%s" is also on %s' % (x['label'], ', '.join(sc.describe_slot(s) for s in dups
                                                                           if s != (side, ctl, layer, g))), 5)
        self.changed()

    def _cleanup(self, side, ctl):
        b = self.profile['binds'].get(side, {}).get(ctl)
        if not b:
            return
        for layer in list(b):
            for g in list(b[layer]):
                if not b[layer][g]:
                    del b[layer][g]
            if not b[layer]:
                del b[layer]
        if not b:
            del self.profile['binds'][side][ctl]

    def _axis_rows(self, side, ax):
        cfg = axis_cfg(self.profile, side, ax, create=True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=8, margin_bottom=8,
                      margin_start=10, margin_end=10)
        top = Gtk.Box(spacing=6)
        top.append(Gtk.Label(label='Star Citizen axis actions', xalign=0, hexpand=True, css_classes=['slotname']))
        add = Gtk.Button(icon_name='list-add-symbolic', css_classes=['flat'])

        def added(x):
            e = {'m': x['m'], 'a': x['a']}
            if e not in cfg['actions']:
                cfg['actions'].append(e)
            cfg['mouse'] = None
            self.changed()
        add.connect('clicked', lambda b: self._pick_action(b, True, added))
        top.append(add)
        box.append(top)
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2, column_spacing=4,
                           row_spacing=4)
        for i, e in enumerate(cfg['actions']):
            def rm(i=i):
                del cfg['actions'][i]
                self.changed()
            flow.append(self._chip(e, rm))
        if cfg.get('mouse'):
            def rmm():
                cfg['mouse'] = None
                self.changed()
            flow.append(self._chip({'m': 'stickmap', 'a': 'Mouse %s (free look)' % cfg['mouse']['axis'].upper()}, rmm))
        box.append(flow)
        grid = Gtk.Grid(column_spacing=10, row_spacing=4)
        inv = Gtk.Switch(active=bool(cfg.get('invert')), halign=Gtk.Align.START)

        def set_inv(s, _p):
            cfg['invert'] = s.get_active()
            self.changed(rebuild=False)
        inv.connect('notify::active', set_inv)
        grid.attach(Gtk.Label(label='Invert', xalign=0), 0, 0, 1, 1)
        grid.attach(inv, 1, 0, 1, 1)
        for r, (key, lab, mx) in enumerate((('deadzone', 'Deadzone', 0.3), ('curve', 'Curve', 1.0)), start=1):
            sc_ = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, mx, 0.01)
            sc_.set_value(float(cfg.get(key) or 0))
            sc_.set_hexpand(True)
            sc_.set_draw_value(True)
            sc_.set_digits(2)

            def set_v(s, key=key):
                cfg[key] = round(s.get_value(), 3)
                self.changed(rebuild=False)
            sc_.connect('value-changed', set_v)
            grid.attach(Gtk.Label(label=lab, xalign=0), 0, r, 1, 1)
            grid.attach(sc_, 1, r, 1, 1)
        box.append(grid)
        return box

    # ------------------------------------------------------------------ action picker
    def _pick_action(self, anchor, axis, cb):
        pop = Gtk.Popover()
        pop.set_parent(anchor)
        v = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_top=6, margin_bottom=6,
                    margin_start=6, margin_end=6)
        entry = Gtk.SearchEntry(placeholder_text='Search %s actions…' % ('axis' if axis else 'button'))
        v.append(entry)
        scroll = Gtk.ScrolledWindow(min_content_height=420, min_content_width=460)
        lb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        scroll.set_child(lb)
        v.append(scroll)
        pop.set_child(v)
        results = []

        def choose(x):
            pop.popdown()
            GLib.idle_add(lambda: (cb(x), False)[1])

        def refill(*_):
            nonlocal results
            while (r := lb.get_first_child()) is not None:
                lb.remove(r)
            results = self.cat.search(entry.get_text(), axis=axis, limit=250)
            for x in results:
                lab = Gtk.Label(xalign=0, wrap=True)
                lab.set_markup('<span foreground="%s" weight="bold">%s</span>\n<span size="small" alpha="65%%">%s · %s</span>'
                               % (rgba(sc.CAT_COLORS.get(x['cat'], (1, 1, 1))), GLib.markup_escape_text(x['label']),
                                  GLib.markup_escape_text(x['group']), x['a']))
                btn = Gtk.Button(child=lab, css_classes=['flat'])
                btn.set_tooltip_text(x.get('desc') or '')
                btn.connect('clicked', lambda _b, x=x: choose(x))
                lb.append(btn)

        entry.connect('search-changed', refill)
        entry.connect('activate', lambda *_: results and choose(results[0]))
        pop.connect('closed', lambda p: GLib.idle_add(lambda: (p.unparent(), False)[1]))
        refill()
        self.popover = pop
        pop.popup()
        entry.grab_focus()

    # ------------------------------------------------------------------ learning
    def _learn(self, btn, side, ctl):
        self.learning = (side, ctl)
        self.toast('Press the physical control for %s %s…' % (SIDE_NAME[side], BUTTON_LABEL[ctl]), 4)

        def got(rside, src):
            GLib.idle_add(self._learned, rside, ctl, src)
        self.engine.learn_cb = got

    def _learned(self, side, ctl, src):
        hwmap = self.profile.setdefault('hw', {}).setdefault(side, {})
        old = list(source_of(self.profile, side, ctl))
        for other in model.BUTTON_IDS:
            if other != ctl and list(source_of(self.profile, side, other)) == list(src):
                hwmap[other] = old
        hwmap[ctl] = list(src)
        self.learning = None
        self.toast('%s %s is now physical %s %s' % (SIDE_NAME[side], BUTTON_LABEL[ctl], src[0], src[1]))
        self.changed()
        return False

    def _learn_modifier(self, *_):
        self.toast('Press the button you want as MODIFIER…', 4)
        self.learning = ('mod', None)

        def got(side, src):
            def apply():
                ctl = self.engine.src.get((side,) + tuple(src))
                self.learning = None
                if ctl:
                    self.profile['modifier'] = [side, ctl]
                    self.toast('Modifier is now %s %s' % (SIDE_NAME[side], BUTTON_LABEL[ctl]))
                    self.changed()
                    self._refresh_setup()
                return False
            GLib.idle_add(apply)
        self.engine.learn_cb = got

    # ================================================================== FLY PAGE
    def _build_fly_page(self):
        self.fly_area = Gtk.DrawingArea(hexpand=True, vexpand=True, focusable=True, can_focus=True)
        self.fly_area.set_draw_func(lambda a, cr, w, h: self.game.draw(cr, w, h, any(self.engine.connected().values())))
        keys = Gtk.EventControllerKey()

        def key(c, kv, code, st):
            if kv in (Gdk.KEY_r, Gdk.KEY_R):
                self.game.reset()
                return True
            if kv in (Gdk.KEY_v, Gdk.KEY_V):
                self.game.third = not self.game.third
                return True
            return False
        keys.connect('key-pressed', key)
        self.fly_area.add_controller(keys)
        page = self.stack.add_titled(self.fly_area, 'fly', 'Test flight')
        page.set_icon_name('airplane-mode-symbolic')

    # ================================================================== SETUP PAGE
    def _build_setup_page(self):
        pg = Adw.PreferencesPage()
        # --- Star Citizen
        g = Adw.PreferencesGroup(title='Star Citizen')
        self.row_sc = Adw.ActionRow(title='Game folder')
        g.add(self.row_sc)
        r = Adw.ActionRow(title='Write the key layout into Star Citizen',
                          subtitle='Then in game: Options → Keybindings → Control Profiles → "StickMap". '
                                   'Do this again after changing mappings.')
        b = Gtk.Button(label='Write layout', valign=Gtk.Align.CENTER, css_classes=['suggested-action'])
        b.connect('clicked', self._write_layout)
        r.add_suffix(b)
        g.add(r)
        self.row_hook = Adw.ActionRow(title='Start with Star Citizen')
        self.hook_btn = Gtk.Button(valign=Gtk.Align.CENTER)
        self.hook_btn.connect('clicked', self._toggle_hook)
        self.row_hook.add_suffix(self.hook_btn)
        g.add(self.row_hook)
        pg.add(g)
        # --- charts
        g = Adw.PreferencesGroup(title='Charts')
        r = Adw.ActionRow(title='Export binding charts',
                          subtitle='PDF (A3 overview + full table per stick) and PNG images into %s' % EXPORT_DIR)
        b = Gtk.Button(label='Export', valign=Gtk.Align.CENTER)
        b.connect('clicked', self._export_charts)
        r.add_suffix(b)
        g.add(r)
        pg.add(g)
        # --- profile
        g = Adw.PreferencesGroup(title='Profile')
        self.name_row = Adw.EntryRow(title='Profile name')
        self.name_row.set_text(self.profile.get('name', 'StickMap'))
        self.name_row.connect('changed', lambda e: (self.profile.__setitem__('name', e.get_text()),
                                                    self.changed(rebuild=False)))
        g.add(self.name_row)
        self.mod_row = Adw.ActionRow(title='Modifier button')
        b = Gtk.Button(label='Choose…', valign=Gtk.Align.CENTER)
        b.connect('clicked', self._learn_modifier)
        self.mod_row.add_suffix(b)
        g.add(self.mod_row)
        hold = Adw.SpinRow.new_with_range(0.2, 1.5, 0.05)
        hold.set_title('Hold time (seconds)')
        hold.set_value(float(self.profile.get('hold_time', 0.5)))
        hold.connect('notify::value', lambda s, _p: (self.profile.__setitem__('hold_time', round(s.get_value(), 2)),
                                                     self.changed(rebuild=False)))
        g.add(hold)
        r = Adw.ActionRow(title='Import a Joystick Gremlin profile',
                          subtitle='A zip or folder with the Gremlin .xml and the Star Citizen layout .xml')
        b = Gtk.Button(label='Import…', valign=Gtk.Align.CENTER)
        b.connect('clicked', self._import)
        r.add_suffix(b)
        g.add(r)
        r = Adw.ActionRow(title='Start over',
                          subtitle='Go back to the last imported profile (or an empty one if you never imported)')
        b = Gtk.Button(label='Reset', valign=Gtk.Align.CENTER, css_classes=['destructive-action'])
        b.connect('clicked', self._reset_profile)
        r.add_suffix(b)
        g.add(r)
        pg.add(g)
        # --- app
        g = Adw.PreferencesGroup(title='App')
        r = Adw.ActionRow(title='Add StickMap to the app menu')
        b = Gtk.Button(label='Add', valign=Gtk.Align.CENTER)
        b.connect('clicked', lambda *_: self.toast('Added: %s' % integrate.install_desktop()))
        r.add_suffix(b)
        g.add(r)
        keep = Adw.SwitchRow(title='Keep sending to the game after closing this window',
                             subtitle='Runs quietly in the background so the sticks keep working in game')
        keep.set_active(self.state.get('keep_running', True))
        keep.connect('notify::active', lambda s, _p: (self.state.__setitem__('keep_running', s.get_active()),
                                                      save_state(self.state)))
        g.add(keep)
        pg.add(g)
        page = self.stack.add_titled(pg, 'setup', 'Setup & export')
        page.set_icon_name('emblem-system-symbolic')
        self._refresh_setup()

    def _refresh_setup(self):
        self.row_sc.set_subtitle(self.sc_dir or 'Not found')
        m = self.profile['modifier']
        self.mod_row.set_subtitle('%s %s' % (SIDE_NAME[m[0]], BUTTON_LABEL[m[1]]))
        script = integrate.launch_script(self.sc_dir)
        if not script:
            self.row_hook.set_subtitle('No LUG Helper sc-launch.sh found next to the game prefix')
            self.hook_btn.set_sensitive(False)
            self.hook_btn.set_label('Set up')
            return
        on = integrate.hook_installed(script)
        self.row_hook.set_subtitle(('Installed in %s. ' % script if on else
                                    'Adds 4 lines to %s: hides the physical VKB sticks from the game and '
                                    'starts StickMap when you launch. A backup is kept. ' % script))
        self.hook_btn.set_label('Remove' if on else 'Set up')
        self.hook_btn.set_css_classes([] if on else ['suggested-action'])
        self.hook_btn.set_sensitive(True)

    def _toggle_hook(self, *_):
        script = integrate.launch_script(self.sc_dir)
        try:
            if integrate.hook_installed(script):
                integrate.remove_hook(script)
                self.toast('Removed from sc-launch.sh')
            else:
                bk = integrate.install_hook(script)
                self.toast('sc-launch.sh updated (backup: %s)' % os.path.basename(bk), 5)
        except OSError as ex:
            self.toast('Could not change sc-launch.sh: %s' % ex, 6)
        self._refresh_setup()

    def _write_layout(self, *_):
        if not self.sc_dir:
            self.toast('Star Citizen folder not found', 5)
            return
        path = sc.install_layout(self.profile, self.cat, self.sc_dir)
        d = sc.duplicates(self.profile)
        msg = 'Layout written: %s' % os.path.basename(path)
        if d:
            msg += ' — %d action(s) are on more than one control; the game keeps only one of each.' % len(d)
        self.toast(msg, 6)

    def _export_charts(self, *_):
        os.makedirs(EXPORT_DIR, exist_ok=True)
        base = ''.join(ch if ch.isalnum() or ch in ' -_' else '_' for ch in self.profile.get('name', 'StickMap')).strip()
        pdf = os.path.join(EXPORT_DIR, base + '.pdf')
        chart.export_pdf(pdf, self.profile, self.cat)
        chart.export_png(os.path.join(EXPORT_DIR, base + ' (screen).png'), self.profile, self.cat, chart.DARK)
        chart.export_png(os.path.join(EXPORT_DIR, base + ' (print).png'), self.profile, self.cat, chart.LIGHT)
        Gio.AppInfo.launch_default_for_uri(GLib.filename_to_uri(EXPORT_DIR), None)
        self.toast('Charts exported to %s' % EXPORT_DIR)

    def _reset_profile(self, *_):
        self.profile = model.load_profile(DEFAULT_PROFILE) if os.path.exists(DEFAULT_PROFILE) \
            else model.empty_profile()
        self.name_row.set_text(self.profile.get('name', ''))
        self.changed()
        self._refresh_setup()
        self.toast('Profile reset')

    def _import(self, *_):
        dlg = Gtk.FileDialog(title='Choose the Gremlin zip, or the Gremlin .xml inside the folder')

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            try:
                prof = import_package(f.get_path())
            except Exception as ex:  # noqa
                self.toast('Import failed: %s' % ex, 8)
                return
            self.profile = prof
            model.save_profile(prof, model.IMPORTED_PATH)
            try:
                stickphoto.extract_from(f.get_path())
            except (OSError, ValueError, zipfile.BadZipFile):
                pass
            self.name_row.set_text(prof.get('name', ''))
            self.changed()
            self._refresh_setup()
            self.toast('Imported "%s"' % prof['name'])
        dlg.open(self, None, done)


def import_package(path):
    """Find the Gremlin profile + SC layout in a zip/folder/xml path and import them."""
    if zipfile.is_zipfile(path):
        out = tempfile.mkdtemp(prefix='stickmap-import-')
        with zipfile.ZipFile(path) as z:
            for i, info in enumerate(z.infolist()):
                if info.filename.lower().endswith('.xml') and info.file_size < 20_000_000:
                    with z.open(info) as src, open(os.path.join(out, '%03d.xml' % i), 'wb') as dst:
                        dst.write(src.read())
                    with open(os.path.join(out, '%03d.name' % i), 'w') as nf:
                        nf.write(os.path.basename(info.filename))
        folder = out
    else:
        folder = os.path.dirname(path) if os.path.isfile(path) else path
    grem, layout = None, None
    for fn in sorted(os.listdir(folder)):
        if not fn.lower().endswith('.xml'):
            continue
        p = os.path.join(folder, fn)
        name = fn
        if os.path.exists(p[:-4] + '.name'):
            with open(p[:-4] + '.name') as nf:
                name = nf.read()
        try:
            tag = next(ET.iterparse(p, events=('start',)))[1].tag
        except (ET.ParseError, StopIteration):
            continue
        if tag == 'profile' and grem is None:
            grem = (p, name)
        elif tag == 'ActionMaps' and 'clear' not in name.lower() and layout is None:
            layout = (p, name)
    if not grem or not layout:
        raise ValueError('need a Joystick Gremlin profile and a Star Citizen layout_*.xml')
    nm = os.path.splitext(layout[1])[0].replace('layout_', '').replace('_exported', '')
    prof, _ = gremlin.import_gremlin(grem[0], layout[0], nm)
    return prof


class App(Adw.Application):
    def __init__(self):
        super().__init__(application_id='dev.stickmap.StickMap', flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        Adw.StyleManager.get_default().set_color_scheme(Adw.ColorScheme.FORCE_DARK)

    def do_activate(self):
        win = self.get_active_window() or Window(self)
        win.present()
