# StickMap

Maps two **VKB Gladiator NXT EVO** sticks for **Star Citizen on Linux**. It does on Linux what
Joystick Gremlin + vJoy do on Windows (tap / hold / modifier layers on top of the game's own
bindings), and comes with a graphical editor, printable binding charts and a small test-flight
game for trying out your controls.

![Mappings tab](docs/mappings.jpg)

## Features

- **Live mapping editor.** Press any control on a stick and the app jumps to it. Each control
  has four slots: *Tap*, *Hold [H]*, *Modifier [M]* and *Modifier + Hold [M][H]*. You add actions
  from a search box listing every Star Citizen action, with the in-game names read straight from
  your game install, so the list stays current with each patch. Double tap [DT] is left to the
  game.
- **Virtual sticks for the game.** StickMap reads the physical sticks and feeds Star Citizen two
  virtual joysticks, *StickMap Left* (js1) and *StickMap Right* (js2). The physical sticks are
  hidden from the game, so there are no double inputs. No vJoy, no kernel modules, no root.
- **Test flight.** A small space sandbox driven by the same Star Citizen actions your sticks
  trigger: fly through gates, shoot drones, fire missiles, try decoupled mode, boost and brake.
  You see your ship from behind (press **V** for the cockpit view). Every button press and axis
  move is written on screen, for example *Right stick button 1 (Main trigger stage 1) pressed,
  mapped to Weapon Preset - Fire*, or *unmapped*.
- **Binding charts.** Export a PDF (an A3 overview plus a full table per stick) and PNG images,
  colour-coded by category.
- **A picture of your stick.** If the binding pack you import has a photo of the NXT EVO in its
  charts (Sub's pack does), StickMap uses that photo on the charts and in the editor, with each
  control glowing as you press it. The photo stays on your machine in `~/.config/stickmap/`.
  Without one you get a drawing of the stick (shown in the screenshots here).
- **Joystick Gremlin import.** Load a Gremlin (R13/R14) profile together with the Star Citizen
  layout it was made for, such as a downloaded binding pack. Tested with *Sub's Curated
  Bindings – Enhanced 4.8.0 for dual Gladiator NXT*.
- **Game launch integration** for LUG Helper installs: one click adds StickMap to `sc-launch.sh`.

|                                       |                             |
|---------------------------------------|-----------------------------|
| ![Test flight](docs/test-flight.jpg)  | ![Setup](docs/setup.jpg)    |

![Exported chart](docs/chart.png)

## Requirements

- Linux with Python 3.14+ (it reads the game files with the standard-library `compression.zstd`)
- GTK 4, libadwaita 1.x, PyGObject, pycairo, python-evdev, numpy
- Read access to `/dev/input/event*` for the sticks and write access to `/dev/uinput`. Most
  desktops give the logged-in user both. If not, see *Troubleshooting*.

On Arch / CachyOS:

```bash
sudo pacman -S --needed python python-gobject gtk4 libadwaita python-cairo python-evdev python-numpy
```

## Run it

```bash
git clone <this repo> ~/stickmap
python3 ~/stickmap/stickmap.py
```

To get a launcher in your app menu, use **Setup & export → Add StickMap to the app menu**.

StickMap starts with an empty profile. Either build your own on the Mappings tab, or import a
binding pack: **Setup & export → Import…**, then pick the pack's zip (or the Gremlin `.xml` inside
it). The list of actions is read from your Star Citizen install, so the game must be installed
(StickMap looks in the usual LUG Helper and Lutris locations).

### Trying out your controls

1. Open StickMap. The header should show **Left ✔ Right ✔**.
2. On the **Mappings** tab, press a button or hat on either stick. The control lights up green
   on the drawing of the stick, its box on the chart lights up, and the editor on the right jumps
   to it. Move an axis to see its bar move in the
   *Axes* box.
3. On the **Test flight** tab, fly around. Top left lists every button you press and axis you
   move, with the button number and what it's mapped to (orange when it isn't mapped). Top right
   shows each Star Citizen action as it fires, colour-coded by category. **R** resets the
   scene and **V** switches between the chase and cockpit views.

## Set up Star Citizen (once)

On the **Setup & export** tab:

1. **Write layout.** This saves `layout_StickMap_exported.xml` into the game's
   `user/client/0/controls/mappings` folder. In game, go to *Options → Keybindings → Control
   Profiles* and pick **StickMap**. After changing mappings, write it again and reload the
   profile in game.
2. **Start with Star Citizen → Set up.** This adds a few lines to the LUG Helper `sc-launch.sh`
   (and keeps a backup as `sc-launch.sh.before-stickmap`). They start StickMap in the background
   when you launch the game, and hide the physical VKB sticks from it. **Remove** takes them out
   again. If you move the StickMap folder, click *Set up* again so the path is updated.

After that, just launch the game the way you normally do.

## How it works

```
VKB sticks ──evdev──► StickMap engine ──uinput──► "StickMap Left/Right" ──Wine/SDL──► Star Citizen
                       tap / hold / modifier                79 buttons + 8 axes each
```

- Every slot that has actions (control × layer × tap/hold) gets its own virtual button.
  Slots with exactly the same actions share one. The exported layout binds the actions to those
  virtual buttons.
- *Hold* fires after the hold time (0.5 s by default, adjustable). If every action on a hold
  only reacts to a single press or tap, StickMap sends a short pulse. Otherwise the virtual
  button stays down while you hold.
- Axes pass straight through, with optional invert, deadzone and curve. An axis can drive the
  mouse instead (used for free-look on the right A1 hat).
- The virtual sticks have 8 axes on purpose: Wine treats a 6-axis device with many buttons as
  an Xbox pad.
- The action list comes from `Data.p4k` (`defaultProfile.xml` and the English `global.ini`) and
  is cached in `~/.cache/stickmap/`. It is rebuilt automatically when the game updates.

Files: your profile lives in `~/.config/stickmap/profile.json`, and the last imported profile in
`~/.config/stickmap/imported.json` (used by *Start over*). Charts are exported to
`~/Documents/StickMap/`.

## Command line

| Command                          | What it does                                                    |
|----------------------------------|-----------------------------------------------------------------|
| `stickmap.py`                    | open the app                                                    |
| `stickmap.py --run`              | run the mapper in the background without a window               |
| `stickmap.py --ensure-output`    | used by `sc-launch.sh`: start the background mapper if needed   |

Only one StickMap runs at a time. Opening the window takes over from the background mapper, and
closing it hands back (you can turn that off in Setup).

## Troubleshooting

- **A stick shows ✘.** Check that it appears in `ls /dev/input/by-id/ | grep VKB`, and that your
  user can read the `event` device.
- **"Cannot create virtual joysticks".** `/dev/uinput` isn't writable. Add a udev rule such as
  `KERNEL=="uinput", TAG+="uaccess"`, or add your user to a group that owns it.
- **A control lights up in the wrong place.** Select it and click **Re-detect**, then press the
  real control.
- **An axis feels backwards.** Toggle **Invert** on it. The test flight and the game use the
  same value.
- **The game numbers the sticks the other way round** (js1/js2 swapped). Check in *Keybindings*
  by pressing a button, and reorder the devices in Star Citizen's advanced controls settings.
- **Star Citizen keeps one joystick binding per action.** The editor warns you when the same
  action is on two controls.

## Credits

The screenshots show **Sub's Curated Bindings** by SubliminalsTV, imported with StickMap. Get the
pack from its authors; it isn't included here. Action names and labels are read from your own
Star Citizen install (© Cloud Imperium Games). VKB and Gladiator are trademarks of VKB-Sim. This
project isn't affiliated with any of them.

## License

MIT, see [LICENSE](LICENSE).
