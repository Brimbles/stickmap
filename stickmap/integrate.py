"""Desktop launcher, single-instance handling and the LUG sc-launch.sh hook."""
import os, sys, signal, shutil, subprocess

HOME = os.path.expanduser('~')
APP = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', 'stickmap.py'))
ICON = os.path.abspath(os.path.join(os.path.dirname(__file__), 'data', 'stickmap.svg'))
PIDFILE = os.path.join(HOME, '.cache', 'stickmap', 'engine.pid')
DESKTOP = os.path.join(HOME, '.local', 'share', 'applications', 'stickmap.desktop')
BEGIN, END = '# >>> StickMap >>>', '# <<< StickMap <<<'
HIDE_ENV = 'SDL_JOYSTICK_BLACKLIST_DEVICES="0x231d/0x0200,0x231d/0x0201"'


# ------------------------------------------------------------------ single instance
def write_pid(mode):
    os.makedirs(os.path.dirname(PIDFILE), exist_ok=True)
    with open(PIDFILE, 'w') as f:
        f.write('%d %s\n' % (os.getpid(), mode))


def clear_pid():
    try:
        with open(PIDFILE) as f:
            pid = int(f.read().split()[0])
        if pid == os.getpid():
            os.remove(PIDFILE)
    except (OSError, ValueError, IndexError):
        pass


def running():
    """(pid, mode) of another live StickMap process, else None."""
    try:
        with open(PIDFILE) as f:
            pid, mode = f.read().split()[:2]
        pid = int(pid)
        if pid == os.getpid():
            return None
        with open('/proc/%d/cmdline' % pid, 'rb') as f:
            if b'stickmap' not in f.read():
                return None
        return pid, mode
    except (OSError, ValueError):
        return None


def spawn_background():
    subprocess.Popen([sys.executable, APP, '--run'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)


def ensure_output():
    """Called from the game launch script: make sure sticks are being sent to the game."""
    r = running()
    if r and r[1] == 'gui':
        os.kill(r[0], signal.SIGUSR1)
    elif not r:
        spawn_background()


def stop_background():
    r = running()
    if r and r[1] == 'run':
        os.kill(r[0], signal.SIGTERM)
        return True
    return False


# ------------------------------------------------------------------ desktop entry
def install_desktop():
    os.makedirs(os.path.dirname(DESKTOP), exist_ok=True)
    with open(DESKTOP, 'w') as f:
        f.write('[Desktop Entry]\nType=Application\nName=StickMap\n'
                'Comment=Map dual VKB Gladiator sticks for Star Citizen\n'
                'Exec=%s %s\nIcon=%s\nCategories=Game;Utility;\nTerminal=false\n' % (sys.executable, APP, ICON))
    return DESKTOP


# ------------------------------------------------------------------ sc-launch.sh
def launch_script(sc_dir):
    """LUG Helper launch script for the prefix that holds this Star Citizen folder."""
    if not sc_dir:
        return None
    p = os.path.abspath(sc_dir)
    while p and p != '/':
        if os.path.basename(p) == 'drive_c':
            s = os.path.join(os.path.dirname(p), 'sc-launch.sh')
            return s if os.path.isfile(s) else None
        p = os.path.dirname(p)
    return None


def hook_installed(script):
    try:
        with open(script) as f:
            return BEGIN in f.read()
    except OSError:
        return False


def install_hook(script):
    with open(script) as f:
        txt = f.read()
    if BEGIN in txt:
        txt = remove_block(txt)
    block = ('%s\n# Hide the physical VKB sticks from the game and start StickMap (it feeds\n'
             '# the game two virtual sticks with your mappings). Remove via StickMap > Setup.\n'
             'export %s\n"%s" "%s" --ensure-output\n%s\n') % (BEGIN, HIDE_ENV, sys.executable, APP, END)
    anchor = '##################\n# Wine binary path'
    if anchor in txt:
        txt = txt.replace(anchor, block + '\n' + anchor, 1)
    else:
        idx = txt.find('"$wine_path"/wine ')
        txt = txt[:idx] + block + '\n' + txt[idx:] if idx >= 0 else txt + '\n' + block
    backup = script + '.before-stickmap'
    if not os.path.exists(backup):
        shutil.copy2(script, backup)
    with open(script, 'w') as f:
        f.write(txt)
    return backup


def remove_block(txt):
    a = txt.find(BEGIN)
    b = txt.find(END)
    if a < 0 or b < 0:
        return txt
    b += len(END)
    for _ in range(2):  # the block's own newline + the blank line added after it
        if b < len(txt) and txt[b] == '\n':
            b += 1
    return txt[:a] + txt[b:]


def remove_hook(script):
    with open(script) as f:
        txt = f.read()
    with open(script, 'w') as f:
        f.write(remove_block(txt))
