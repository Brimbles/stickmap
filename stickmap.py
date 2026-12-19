#!/usr/bin/env python3
"""StickMap — map dual VKB Gladiator NXT EVO sticks for Star Citizen on Linux.

  stickmap.py                 open the app
  stickmap.py --run           run the remapper in the background (no window)
  stickmap.py --ensure-output used by the game launch script
"""
import os, sys, signal, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def run_headless():
    from stickmap import model, sc, integrate
    from stickmap.engine import Engine
    cat, _ = sc.load_catalog()
    prof = model.load_profile(model.PROFILE_PATH) if os.path.exists(model.PROFILE_PATH) else model.empty_profile()
    en = Engine(prof, cat)
    en.start()
    if not en.set_output(True):
        print(en.error, file=sys.stderr)
        sys.exit(1)
    integrate.write_pid('run')
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    signal.signal(signal.SIGINT, lambda *_: stop.append(1))
    try:
        while not stop:
            time.sleep(0.5)
    finally:
        en.stop()
        integrate.clear_pid()


def main():
    args = sys.argv[1:]
    if '--run' in args:
        return run_headless()
    if '--ensure-output' in args:
        from stickmap import integrate
        return integrate.ensure_output()
    from stickmap.ui import App
    return App().run([sys.argv[0]])


if __name__ == '__main__':
    sys.exit(main() or 0)
