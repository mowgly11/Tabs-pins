# Commander

A tiny Windows desktop overlay for putting **named labels on top of any program**.
Run one exe, create labels, and drag them anywhere on screen - or pin a label to a
specific window so it sticks to that window and follows it around.

Commander lives in the **system tray** and runs quietly in the background. It can also
**auto-label your Claude Code terminals** with the project folder name.

![The label pills and the control panel](commander.png)

---

## Features

- **Overlay labels** - glossy, rounded, always-readable pills you drop anywhere on screen.
- **Two ways to create** - type a name and hit **Add**, or **drag** a fresh label out of
  the app and drop it exactly where you want.
- **Pin to a window** - a label can stick to a specific window's top-left corner, follow
  it as it moves, hide when it's minimized, and layer correctly (on top of *its* window,
  but still coverable by other windows).
- **On-label controls** - every label carries a **×** (delete) and a **pin** button.
- **Runs in the system tray** - no always-open window; click the tray icon to open the panel.
- **Auto-label Claude Code terminals** - optionally drop a label named after the project
  folder onto each Claude Code terminal you open, and remove it when that terminal closes.
- **Remembers everything** - text, colour, size, position and pin state persist between runs.
- No install and no Python required to run - it's a single self-contained `.exe`.

---

## Run it

Double-click **`dist\Commander.exe`**.

Commander starts **in the system tray** - the control panel does not pop up. A Commander
icon (a location-pin badge) appears in the tray.

> On Windows 11, new tray icons start in the hidden **"^" overflow** flyout. Drag the
> Commander icon onto the visible tray if you want it always in reach.

- **Open the panel** - click the tray icon, or right-click it → **Open Commander**.
- **Hide the panel** - click **Minimize**, or close the window (**✕**). It returns to the
  tray and keeps running; your labels stay on screen.
- **Quit** - right-click the tray icon → **Quit**, or use the panel's **Quit** button.

---

## Using labels

### Create
- **Type a name** in the box and press **＋ Add** (or Enter) - the label appears centered.
- **Or drag it out** - press the **"Drag a new label onto the screen"** strip and drag;
  a new label is born under your cursor and drops wherever you release it.

### Move
Drag a label with the mouse and drop it on top of any window.

### Pin to a window
Drag the label over the window you want, then click the **round pin button** on the
right end of the label. The label snaps to that window's **top-left corner** and follows
it around. Click the pin button again to unpin.

- The pin button is **filled** while pinned and a **ring** while free.
- A pinned label sits **directly on top of its own window** in the stacking order: always
  above that window, but any *other* window you bring forward will also cover it - it
  belongs to its window, it does not float over everything.
- It **hides** while its window is minimized and reappears when the window comes back.
- Drag a pinned label to fine-tune where on the window it sits - the offset is remembered.
- You can also pin from the panel (**Pin to window** / **Unpin**) or the label's
  right-click menu.
- **Free-floating (un-pinned) labels stay on top of everything**, like sticky notes.

### Delete
Click the small **×** button on the label. (Or select it in the panel and hit **Delete**,
or right-click the label → **Delete**.)

### Edit
- **Rename** - double-click the label, or select it and hit **Rename**.
- **Recolour** - right-click → **Colour… / Next colour**, or the **Colour** button.
- **Resize text** - right-click → **Bigger / Smaller**.
- **Lock dragging** - freezes every label in place so you can't nudge them by accident.

---

## Auto-label Claude Code terminals

Commander can automatically drop a label named after the **project folder** onto each
Claude Code terminal you open, pinned to that terminal window - and remove it when the
terminal closes.

### How it works

1. A global Claude Code **SessionStart hook** runs `Commander.exe --claude-register`
   whenever a session starts. That headless call records which terminal window just
   opened and in which folder (a small JSON file under `%APPDATA%\Commander\requests\`).
2. The **Commander app running in the tray** watches for those records and creates a
   label named after the folder, pinned to that terminal window.
3. When you **close that terminal**, its label is removed automatically.

### Setup

The hook lives in your global Claude Code settings, `~/.claude/settings.json`:

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "D:\\workspace\\commander\\dist\\Commander.exe",
            "args": ["--claude-register"],
            "async": true,
            "timeout": 10
          }
        ]
      }
    ]
  }
}
```

(Adjust the `command` path if you move the exe.)

### Requirements & notes

- **Keep Commander running** in the tray. If it isn't running when a terminal opens,
  that session is skipped. Add `Commander.exe` to your Windows **Startup** folder so it's
  always available in the background.
- The hook applies to **newly opened** terminals - an already-open session isn't
  retroactively labelled.
- **Windows Terminal** uses one window for all its tabs, so multiple Claude sessions in
  tabs of the same window share a handle and dedupe to a single label. Use separate
  terminal windows for one label per session.
- **To turn it off**, remove the `SessionStart` hook from `~/.claude/settings.json`
  (or run `/hooks` inside Claude Code).

---

## Where your data lives

Everything is saved automatically under `%APPDATA%\Commander\`:

- `labels.json` - your saved labels (text, colour, size, position, pin state).
- `requests\` - short-lived hand-off files from `--claude-register` (auto-consumed).

Auto-created Claude-session labels are **not** persisted - they exist only while their
terminal is open.

---

## Building from source

Requires Python 3.11+ on Windows.

```bat
build.bat
```

That installs the build dependencies, regenerates the icon, and produces
`dist\Commander.exe`. The equivalent manual command:

```bat
python -m pip install pyinstaller pystray pillow
python make_icon.py
python -m PyInstaller --noconfirm --clean --onefile --windowed --name Commander ^
  --icon=commander.ico ^
  --add-data "commander.ico;." ^
  --hidden-import=pystray._win32 ^
  commander.py
```

You can also just run it without building: `python commander.py`.

---

## Project layout

| File | Purpose |
|------|---------|
| `commander.py` | The whole app (UI, overlay labels, window tracking, tray, Claude hook mode). |
| `make_icon.py` | Draws `commander.ico` / `commander.png` from the shared logo function. |
| `commander.ico` / `commander.png` | App logo (exe icon, window icon, tray icon). |
| `build.bat` | One-click rebuild of the exe. |
| `dist\Commander.exe` | The runnable, self-contained app. |

---

## How it's built

Pure Python: **Tkinter** for the UI (all controls and the label pills are hand-drawn on
canvases for rounded corners and gradients), **ctypes** against the Win32 API for window
tracking and Z-order, **pystray** + **Pillow** for the tray icon and logo. No external
services, everything runs locally.
