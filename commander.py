"""
Commander - a modern desktop labeling overlay for Windows.

Create named labels from a sleek control panel, drop each one on top of any
program, then tap the pin button on the label to stick it to the window
underneath. Pinned labels snap to the window's top-left corner and follow it.

Everything (text, colour, size, position, attachment) persists between runs.
"""

import json
import math
import os
import queue
import sys
import tempfile
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import colorchooser, simpledialog

APP_NAME = "Commander"
UI_FONT = "Segoe UI"
CHROMA = "#ff00ff"  # chroma-key colour used to fake rounded/transparent corners

# --- theme -----------------------------------------------------------------
BG = "#0d0e14"
CARD = "#161824"
CARD_HI = "#1e2130"
STROKE = "#2a2e42"
TEXT = "#e9ebf5"
MUTED = "#8b90a8"
ACC1 = "#8b5cf6"   # violet
ACC2 = "#4ea1ff"   # blue
DANGER = "#ff6b6b"

PALETTE = [
    "#FFD400", "#FF5C5C", "#4CD964", "#4DA6FF",
    "#C77DFF", "#FF9F45", "#22D3EE", "#F5F5F5",
]

EXCLUDE_TITLES = {APP_NAME, "Attach to window"}


def resource_path(name):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


ICON_PATH = resource_path("commander.ico")


def make_logo_image(size=256):
    """Draw the Commander logo (a location-pin badge) as a PIL image."""
    from PIL import Image, ImageDraw
    top, bot = (0x8b, 0x5c, 0xf6), (0x4e, 0xa1, 0xff)
    grad = Image.new("RGBA", (size, size))
    gd = ImageDraw.Draw(grad)
    for y in range(size):
        t = y / max(1, size - 1)
        c = tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3))
        gd.line([(0, y), (size, y)], fill=c + (255,))
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=255)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)

    d = ImageDraw.Draw(img)
    cx, cy, r = size * 0.5, size * 0.42, size * 0.20
    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255, 255))
    d.polygon([(cx - r * 0.72, cy + r * 0.34), (cx + r * 0.72, cy + r * 0.34),
               (cx, cy + r * 1.75)], fill=(255, 255, 255, 255))
    hr = r * 0.42
    d.ellipse([cx - hr, cy - hr, cx + hr, cy + hr], fill=(0x5b, 0x74, 0xf5, 255))
    return img


def data_dir():
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


SAVE_PATH = os.path.join(data_dir(), "labels.json")
REQ_DIR = os.path.join(data_dir(), "requests")
os.makedirs(REQ_DIR, exist_ok=True)


# --- colour helpers --------------------------------------------------------
def _clamp(v):
    return max(0, min(255, int(round(v))))


def hex2rgb(h):
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def rgb2hex(r, g, b):
    return f"#{_clamp(r):02x}{_clamp(g):02x}{_clamp(b):02x}"


def mix(c1, c2, t):
    a, b = hex2rgb(c1), hex2rgb(c2)
    return rgb2hex(*(a[i] + (b[i] - a[i]) * t for i in range(3)))


def lighten(c, t):
    return mix(c, "#ffffff", t)


def darken(c, t):
    return mix(c, "#000000", t)


def readable_fg(bg):
    try:
        r, g, b = hex2rgb(bg)
    except (ValueError, IndexError):
        return "#101010"
    lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255
    return "#101010" if lum > 0.6 else "#FFFFFF"


# --- rounded-shape drawing helpers -----------------------------------------
def round_hgrad(canvas, x1, y1, x2, y2, r, cl, cr, tags=None):
    """Filled rounded rect with a left→right gradient (cl==cr => solid)."""
    w = x2 - x1
    if w <= 0 or y2 - y1 <= 0:
        return
    r = max(0, min(r, w / 2, (y2 - y1) / 2))
    for x in range(int(x1), int(x2)):
        lx, rx = x - x1, x2 - 1 - x
        if lx < r:
            inset = r - math.sqrt(max(0, r * r - (r - lx) ** 2))
        elif rx < r:
            inset = r - math.sqrt(max(0, r * r - (r - rx) ** 2))
        else:
            inset = 0
        col = cl if cl == cr else mix(cl, cr, lx / max(1, w - 1))
        canvas.create_line(x, y1 + inset, x, y2 - inset, fill=col,
                           tags=tags or ())


def round_vgrad(canvas, x1, y1, x2, y2, r, ctop, cbot, tags=None):
    """Filled rounded rect with a top→bottom gradient."""
    h = y2 - y1
    if h <= 0 or x2 - x1 <= 0:
        return
    r = max(0, min(r, (x2 - x1) / 2, h / 2))
    for y in range(int(y1), int(y2)):
        ty, by = y - y1, y2 - 1 - y
        if ty < r:
            inset = r - math.sqrt(max(0, r * r - (r - ty) ** 2))
        elif by < r:
            inset = r - math.sqrt(max(0, r * r - (r - by) ** 2))
        else:
            inset = 0
        col = mix(ctop, cbot, ty / max(1, h - 1))
        canvas.create_line(x1 + inset, y, x2 - inset, y, fill=col,
                           tags=tags or ())


def round_fill(canvas, x1, y1, x2, y2, r, color, tags=None):
    round_hgrad(canvas, x1, y1, x2, y2, r, color, color, tags)


# ---------------------------------------------------------------------------
# Win32 window tracking (via ctypes, no external deps)
# ---------------------------------------------------------------------------
if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    _u = ctypes.windll.user32
    _u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _u.GetWindowRect.restype = wintypes.BOOL
    _u.IsIconic.argtypes = [wintypes.HWND]
    _u.IsIconic.restype = wintypes.BOOL
    _u.IsWindow.argtypes = [wintypes.HWND]
    _u.IsWindow.restype = wintypes.BOOL
    _u.IsWindowVisible.argtypes = [wintypes.HWND]
    _u.IsWindowVisible.restype = wintypes.BOOL
    _u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _u.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _u.GetForegroundWindow.restype = wintypes.HWND
    _u.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _u.GetWindow.restype = wintypes.HWND
    _u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _u.GetAncestor.restype = wintypes.HWND
    _u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                wintypes.UINT]
    _u.SetWindowPos.restype = wintypes.BOOL
    _GW_HWNDPREV = 3
    _GA_ROOT = 2
    _SWP_KEEP = 0x0002 | 0x0001 | 0x0010  # NOMOVE | NOSIZE | NOACTIVATE
    _ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def list_windows():
        out = []

        def _cb(hwnd, _lp):
            if not _u.IsWindowVisible(hwnd):
                return True
            n = _u.GetWindowTextLengthW(hwnd)
            if n == 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            _u.GetWindowTextW(hwnd, buf, n + 1)
            title = buf.value.strip()
            if title and title not in EXCLUDE_TITLES:
                out.append((int(hwnd), title))
            return True

        _u.EnumWindows(_ENUM(_cb), 0)
        return out

    def window_rect(hwnd):
        r = wintypes.RECT()
        if _u.GetWindowRect(hwnd, ctypes.byref(r)):
            return (r.left, r.top, r.right, r.bottom)
        return None

    def is_window(hwnd):
        return bool(hwnd) and bool(_u.IsWindow(hwnd))

    def is_minimized(hwnd):
        return bool(_u.IsIconic(hwnd))

    def find_window_by_title(title):
        wins = list_windows()
        for hwnd, t in wins:
            if t == title:
                return hwnd
        for hwnd, t in wins:
            if title and (title in t or t in title):
                return hwnd
        return None

    def window_at_point(x, y):
        for hwnd, title in list_windows():
            if is_minimized(hwnd):
                continue
            r = window_rect(hwnd)
            if r and r[0] <= x < r[2] and r[1] <= y < r[3]:
                return (hwnd, title)
        return None

    def foreground_window():
        return int(_u.GetForegroundWindow() or 0)

    def tk_hwnd(win):
        # the real OS top-level handle behind a Tk window
        return int(_u.GetAncestor(win.winfo_id(), _GA_ROOT) or 0)

    def place_above(label_hwnd, target_hwnd):
        # park the label directly on top of its target in the Z-order, so the
        # target's window covers everything below it AND the label, while any
        # window above the target also covers the label.
        prev = int(_u.GetWindow(target_hwnd, _GW_HWNDPREV) or 0)  # window above
        if prev == label_hwnd:
            return  # already sitting just above the target
        _u.SetWindowPos(label_hwnd, prev, 0, 0, 0, 0, _SWP_KEEP)

    def get_window_title(hwnd):
        if not hwnd:
            return ""
        n = _u.GetWindowTextLengthW(hwnd)
        if n == 0:
            return ""
        buf = ctypes.create_unicode_buffer(n + 1)
        _u.GetWindowTextW(hwnd, buf, n + 1)
        return buf.value
else:
    def list_windows():
        return []

    def window_rect(_h):
        return None

    def is_window(_h):
        return False

    def is_minimized(_h):
        return False

    def find_window_by_title(_t):
        return None

    def window_at_point(_x, _y):
        return None

    def foreground_window():
        return 0

    def tk_hwnd(_win):
        return 0

    def place_above(_label_hwnd, _target_hwnd):
        pass

    def get_window_title(_hwnd):
        return ""


def register_session():
    """Headless mode run by the Claude Code SessionStart hook: record which
    terminal window just opened and in which folder, for the running Commander
    to turn into a pinned label."""
    folder = os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
    name = os.path.basename(os.path.normpath(folder)) or folder
    hwnd = foreground_window()
    payload = {"folder": name, "hwnd": hwnd, "title": get_window_title(hwnd)}
    try:
        fd, path = tempfile.mkstemp(prefix="req_", suffix=".json", dir=REQ_DIR)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f)
    except OSError:
        pass


# ---------------------------------------------------------------------------
# Reusable modern widgets
# ---------------------------------------------------------------------------
class RoundButton(tk.Canvas):
    def __init__(self, master, text, command=None, primary=False, danger=False,
                 bg=BG, height=38, radius=11):
        super().__init__(master, height=height, bg=bg, highlightthickness=0, bd=0)
        self.text = text
        self.command = command
        self.primary = primary
        self.danger = danger
        self.radius = radius
        self.hover = False
        self.pressed = False
        self.font = tkfont.Font(family=UI_FONT, size=10, weight="bold")
        self.configure(width=self.font.measure(text) + 40)
        self.bind("<Configure>", lambda e: self._draw(e.width, e.height))
        self.bind("<Enter>", lambda e: self._set("hover", True))
        self.bind("<Leave>", lambda e: (self._set("hover", False),
                                        self._set("pressed", False)))
        self.bind("<ButtonPress-1>", lambda e: self._set("pressed", True))
        self.bind("<ButtonRelease-1>", self._release)

    def _set(self, attr, val):
        setattr(self, attr, val)
        self._redraw()

    def _release(self, e):
        was = self.pressed
        self.pressed = False
        self._redraw()
        if was and 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height():
            if self.command:
                self.command()

    def set_text(self, t):
        self.text = t
        self._redraw()

    def _redraw(self):
        self._draw(self.winfo_width(), self.winfo_height())

    def _draw(self, w, h):
        if w <= 1:
            return
        self.delete("all")
        r = min(self.radius, h // 2)
        if self.primary:
            cl, cr = ACC1, ACC2
            if self.hover:
                cl, cr = lighten(ACC1, .12), lighten(ACC2, .12)
            if self.pressed:
                cl, cr = darken(ACC1, .08), darken(ACC2, .08)
            round_hgrad(self, 1, 1, w - 1, h - 1, r, cl, cr)
            # glossy top sheen
            round_fill(self, 3, 2, w - 3, h // 2, r - 2,
                       mix(mix(cl, cr, .5), "#ffffff", .10))
            fg = "#ffffff"
        else:
            base = CARD_HI
            if self.hover:
                base = lighten(CARD_HI, .06)
            if self.pressed:
                base = darken(CARD_HI, .05)
            round_fill(self, 1, 1, w - 1, h - 1, r, base)
            fg = DANGER if self.danger else TEXT
        self.create_text(w // 2, h // 2, text=self.text, fill=fg, font=self.font)


class RoundEntry(tk.Canvas):
    def __init__(self, master, bg=BG, on_enter=None, height=42):
        super().__init__(master, height=height, bg=bg, highlightthickness=0, bd=0)
        self.focus_on = False
        self.entry = tk.Entry(self, bd=0, relief="flat", bg=CARD_HI, fg=TEXT,
                              insertbackground=ACC2, font=(UI_FONT, 11))
        if on_enter:
            self.entry.bind("<Return>", lambda e: on_enter())
        self.entry.bind("<FocusIn>", lambda e: self._set(True))
        self.entry.bind("<FocusOut>", lambda e: self._set(False))
        self.bind("<Configure>", lambda e: self._draw(e.width, e.height))

    def _set(self, v):
        self.focus_on = v
        self._draw(self.winfo_width(), self.winfo_height())

    def _draw(self, w, h):
        if w <= 1:
            return
        self.delete("all")
        r = min(13, h // 2)
        round_fill(self, 1, 1, w - 1, h - 1, r, CARD_HI)
        if self.focus_on:
            self._ring(1, 1, w - 1, h - 1, r, ACC2)
        self.create_window(16, h // 2, window=self.entry, anchor="w", width=w - 32)

    def _ring(self, x1, y1, x2, y2, r, color):
        self.create_line(x1 + r, y1, x2 - r, y1, fill=color)
        self.create_line(x1 + r, y2, x2 - r, y2, fill=color)
        self.create_line(x1, y1 + r, x1, y2 - r, fill=color)
        self.create_line(x2, y1 + r, x2, y2 - r, fill=color)
        for bb, s in (((x1, y1, x1 + 2 * r, y1 + 2 * r), 90),
                      ((x2 - 2 * r, y1, x2, y1 + 2 * r), 0),
                      ((x1, y2 - 2 * r, x1 + 2 * r, y2), 180),
                      ((x2 - 2 * r, y2 - 2 * r, x2, y2), 270)):
            self.create_arc(*bb, start=s, extent=90, style="arc", outline=color)

    def get(self):
        return self.entry.get()

    def clear(self):
        self.entry.delete(0, "end")


class DragCreate(tk.Canvas):
    """A strip you press-and-drag to fling a new label out onto the screen."""

    def __init__(self, master, manager, bg=BG, height=46):
        super().__init__(master, height=height, bg=bg, highlightthickness=0, bd=0)
        self.manager = manager
        self.label = None
        self.hover = False
        self.font = tkfont.Font(family=UI_FONT, size=10, weight="bold")
        self.bind("<Configure>", lambda e: self._draw(e.width, e.height))
        self.bind("<Enter>", lambda e: self._set(True))
        self.bind("<Leave>", lambda e: self._set(False))
        self.bind("<ButtonPress-1>", self._start)
        self.bind("<B1-Motion>", self._move)
        self.bind("<ButtonRelease-1>", self._drop)

    def _set(self, v):
        self.hover = v
        self._draw(self.winfo_width(), self.winfo_height())

    def _draw(self, w, h):
        if w <= 1:
            return
        self.delete("all")
        r = min(13, h // 2)
        round_fill(self, 1, 1, w - 1, h - 1, r,
                   lighten(CARD_HI, .05) if self.hover else CARD_HI)
        col = ACC2 if self.hover else mix(ACC2, CARD_HI, .35)
        for a, b, c2, d in ((r + 1, 1, w - r - 1, 1), (r + 1, h - 1, w - r - 1, h - 1),
                            (1, r + 1, 1, h - r - 1), (w - 1, r + 1, w - 1, h - r - 1)):
            self.create_line(a, b, c2, d, fill=col, dash=(3, 3))
        for bb, s in (((1, 1, 1 + 2 * r, 1 + 2 * r), 90),
                      ((w - 1 - 2 * r, 1, w - 1, 1 + 2 * r), 0),
                      ((1, h - 1 - 2 * r, 1 + 2 * r, h - 1), 180),
                      ((w - 1 - 2 * r, h - 1 - 2 * r, w - 1, h - 1), 270)):
            self.create_arc(*bb, start=s, extent=90, style="arc", outline=col)
        self.create_text(w // 2, h // 2, fill=lighten(ACC2, .18), font=self.font,
                         text="＋   Drag a new label onto the screen")

    def _start(self, _e):
        text = self.manager.entry.get().strip() or f"Label {self.manager.next_id}"
        self.label = self.manager.begin_drag_label(text)
        self._to_pointer()

    def _move(self, _e):
        if self.label:
            self._to_pointer()

    def _drop(self, _e):
        if self.label:
            self.manager.finish_drag_label(self.label)
            self.label = None
            self.manager.entry.clear()

    def _to_pointer(self):
        try:
            px, py = self.winfo_pointerx(), self.winfo_pointery()
            self.label.win.geometry(
                f"+{px - self.label.w // 2}+{py - self.label.h // 2}")
        except tk.TclError:
            pass


class ScrollFrame(tk.Frame):
    def __init__(self, master, bg=CARD):
        super().__init__(master, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vbar = tk.Scrollbar(self, orient="vertical",
                                 command=self.canvas.yview, width=8,
                                 troughcolor=CARD, bg=STROKE,
                                 activebackground=MUTED, bd=0,
                                 relief="flat", highlightthickness=0)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.vbar.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window((0, 0), window=self.inner,
                                              anchor="nw")
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfig(
            self._win, width=e.width))
        self.canvas.bind("<Enter>", lambda e: self.canvas.bind_all(
            "<MouseWheel>", self._wheel))
        self.canvas.bind("<Leave>", lambda e: self.canvas.unbind_all(
            "<MouseWheel>"))

    def _wheel(self, e):
        self.canvas.yview_scroll(int(-e.delta / 120), "units")


class LabelRow(tk.Canvas):
    def __init__(self, master, manager, label):
        super().__init__(master, height=52, bg=CARD, highlightthickness=0, bd=0)
        self.manager = manager
        self.label = label
        self.hover = False
        self.font = tkfont.Font(family=UI_FONT, size=11)
        self.small = tkfont.Font(family=UI_FONT, size=8, weight="bold")
        self.bind("<Configure>", lambda e: self._draw(e.width, e.height))
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", lambda e: self.manager.select(self.label.id))
        self.bind("<Double-Button-1>", lambda e: self.label.rename())

    def _set_hover(self, v):
        self.hover = v
        self.refresh()

    def refresh(self):
        self._draw(self.winfo_width(), self.winfo_height())

    def _draw(self, w, h):
        if w <= 1:
            return
        self.delete("all")
        sel = self.manager.selected_id == self.label.id
        base = CARD_HI if (sel or self.hover) else mix(CARD, "#ffffff", .015)
        round_fill(self, 2, 3, w - 2, h - 3, 14, base)
        if sel:
            round_vgrad(self, 5, 12, 10, h - 12, 2, ACC1, ACC2)

        cy = h // 2
        sw, sx = 28, 20
        round_fill(self, sx, cy - sw // 2, sx + sw, cy + sw // 2, 9, self.label.bg)
        # glossy sheen on swatch
        round_fill(self, sx + 2, cy - sw // 2 + 2, sx + sw - 2, cy, 7,
                   lighten(self.label.bg, .18))
        if self.label.attach_title:
            fg = readable_fg(self.label.bg)
            self.create_oval(sx + sw - 11, cy - sw // 2 + 4,
                             sx + sw - 4, cy - sw // 2 + 11, fill=fg, outline="")

        tx = sx + sw + 14
        self.create_text(tx, cy, text=self.label.text, anchor="w", fill=TEXT,
                         font=self.font)
        if self.label.attach_title:
            pill_w = self.small.measure("PINNED") + 18
            round_fill(self, w - pill_w - 14, cy - 9, w - 14, cy + 9, 9,
                       mix(ACC2, CARD, .55))
            self.create_text(w - 14 - pill_w // 2, cy, text="PINNED",
                             fill=lighten(ACC2, .2), font=self.small)


# ---------------------------------------------------------------------------
# Overlay label
# ---------------------------------------------------------------------------
class OverlayLabel:
    def __init__(self, manager, data):
        self.manager = manager
        self.id = data["id"]
        self.text = data.get("text", "Label")
        self.x = data.get("x", 200)
        self.y = data.get("y", 200)
        self.bg = data.get("bg", PALETTE[0])
        self.size = data.get("size", 14)
        self.alpha = data.get("alpha", 1.0)
        self.attach_title = data.get("attach_title") or None
        self.attach_hwnd = None
        self.off_x = data.get("off_x", 0)
        self.off_y = data.get("off_y", 0)
        # auto-created labels tied to a Claude Code terminal: deleted when the
        # terminal window closes, and not persisted between runs.
        self.session = data.get("session", False)

        self.hidden = False
        self.topmost = True
        self._press_target = None
        self._dragging = False
        self._pin_x0 = 1e9
        self._close_lo = 1e9
        self._close_hi = 1e9
        self.font = tkfont.Font(family=UI_FONT, size=self.size, weight="bold")

        self._build_window()
        self._render()
        self._apply_topmost()
        self.win.geometry(f"+{self.x}+{self.y}")
        if self.attach_title:
            self.follow()

    def _build_window(self):
        self.win = tk.Toplevel(self.manager.root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.transparent = False
        try:
            self.win.configure(bg=CHROMA)
            self.win.attributes("-transparentcolor", CHROMA)
            self.transparent = True
        except tk.TclError:
            self.win.configure(bg=self.bg)
        try:
            self.win.attributes("-alpha", self.alpha)
        except tk.TclError:
            pass
        self.canvas = tk.Canvas(self.win, highlightthickness=0, bd=0,
                                bg=CHROMA if self.transparent else self.bg)
        self.canvas.pack()
        self.canvas.bind("<Button-1>", self._start_move)
        self.canvas.bind("<B1-Motion>", self._on_move)
        self.canvas.bind("<ButtonRelease-1>", self._stop_move)
        self.canvas.bind("<Double-Button-1>", lambda e: self.rename())
        self.canvas.bind("<Button-3>", self._popup_menu)

    def _render(self):
        self.font.configure(size=self.size)
        padx, pady, gap = 15, 9, 12
        br = max(6, min(self.font.metrics("linespace") // 2, 9))
        btn = 2 * br
        text_w = self.font.measure(self.text)
        w = padx + text_w + gap + btn + 8 + btn + 14
        h = self.font.metrics("linespace") + 2 * pady
        r = max(8, min(h // 2, 18))
        self.w, self.h = w, h
        self.canvas.configure(width=w, height=h,
                              bg=CHROMA if self.transparent else self.bg)
        self.canvas.delete("all")
        fg = readable_fg(self.bg)

        # glossy vertical gradient pill + soft top sheen
        round_vgrad(self.canvas, 0, 0, w, h, r,
                    lighten(self.bg, .22), darken(self.bg, .10))
        round_fill(self.canvas, 3, 2, w - 3, h * 0.52, r - 3,
                   lighten(self.bg, .30))
        self.canvas.create_text(padx, h // 2, text=self.text, fill=fg,
                                font=self.font, anchor="w")

        cy = h // 2
        bx_pin = w - 14 - br
        bx_close = bx_pin - btn - 8

        # delete (×) button
        self.canvas.create_oval(bx_close - br, cy - br, bx_close + br, cy + br,
                                fill=mix(self.bg, "#000000", .12), outline="")
        o = br * 0.42
        for x0, y0, x1, y1 in ((bx_close - o, cy - o, bx_close + o, cy + o),
                               (bx_close - o, cy + o, bx_close + o, cy - o)):
            self.canvas.create_line(x0, y0, x1, y1, fill=fg, width=2,
                                    capstyle="round")

        # pin toggle button
        self.canvas.create_oval(bx_pin - br - 1, cy - br - 1,
                                bx_pin + br + 1, cy + br + 1,
                                fill=mix(self.bg, fg, .16), outline="")
        if self.attach_title:
            self.canvas.create_oval(bx_pin - br, cy - br, bx_pin + br, cy + br,
                                    fill=fg, outline="")
            hr = max(2, br // 3)
            self.canvas.create_oval(bx_pin - hr, cy - hr, bx_pin + hr, cy + hr,
                                    fill=self.bg, outline="")
        else:
            self.canvas.create_oval(bx_pin - br, cy - br, bx_pin + br, cy + br,
                                    outline=fg, width=2)

        self._pin_x0 = bx_pin - br - 5
        self._close_lo = bx_close - br - 5
        self._close_hi = bx_close + br + 5

    # ---- visibility -------------------------------------------------------
    def _hide(self):
        if not self.hidden:
            self.win.withdraw()
            self.hidden = True

    def _show(self):
        if self.hidden:
            self.win.deiconify()
            self.hidden = False
        if self.topmost:
            try:
                self.win.attributes("-topmost", True)
            except tk.TclError:
                pass

    def _apply_topmost(self):
        # free-floating labels stay above everything; pinned labels do NOT,
        # so other windows can sit on top of them.
        self.topmost = not bool(self.attach_title)
        try:
            self.win.attributes("-topmost", self.topmost)
        except tk.TclError:
            pass

    def ensure_shown(self):
        # keep floating labels on screen even when the panel is minimized
        try:
            if not self.win.winfo_viewable():
                self.win.deiconify()
                self.win.attributes("-topmost", True)
        except tk.TclError:
            pass

    # ---- following --------------------------------------------------------
    def follow(self):
        if not self.attach_title:
            return
        if not is_window(self.attach_hwnd):
            if self.session:
                # the Claude Code terminal was closed -> remove its label
                self.manager.delete(self.id)
                return
            self.attach_hwnd = find_window_by_title(self.attach_title)
        if not self.attach_hwnd or is_minimized(self.attach_hwnd):
            self._hide()
            return
        rect = window_rect(self.attach_hwnd)
        if not rect:
            self._hide()
            return
        self.x, self.y = rect[0] + self.off_x, rect[1] + self.off_y
        self.win.geometry(f"+{self.x}+{self.y}")
        self._show()
        # sit right on top of the target window in the Z-order: always above
        # its own window, but any window above the target also covers the label.
        try:
            place_above(tk_hwnd(self.win), self.attach_hwnd)
        except tk.TclError:
            pass

    def attach_to(self, hwnd, title):
        self.attach_hwnd = hwnd
        self.attach_title = title
        self.off_x = self.off_y = 0
        self._apply_topmost()
        self._render()
        self.follow()
        self.manager.save()
        self.manager.refresh_list()

    def detach(self):
        self.x, self.y = self.win.winfo_x(), self.win.winfo_y()
        self.attach_title = None
        self.attach_hwnd = None
        self._apply_topmost()
        self._render()
        self._show()
        self.win.lift()
        self.manager.save()
        self.manager.refresh_list()

    # ---- dragging / buttons ----------------------------------------------
    def _hit(self, event):
        if event.x >= self._pin_x0:
            return "pin"
        if self._close_lo <= event.x <= self._close_hi:
            return "close"
        return None

    def _start_move(self, event):
        self._press_target = self._hit(event)
        if self._press_target:
            return
        if self.manager.locked:
            self._dragging = False
            return
        self._dragging = True
        self._dx, self._dy = event.x, event.y

    def _on_move(self, event):
        if self._press_target or not self._dragging:
            return
        x = self.win.winfo_pointerx() - self._dx
        y = self.win.winfo_pointery() - self._dy
        self.win.geometry(f"+{x}+{y}")

    def _stop_move(self, event):
        target = self._press_target
        self._press_target = None
        if target == "pin":
            if self._hit(event) == "pin":
                self.toggle_pin()
            return
        if target == "close":
            if self._hit(event) == "close":
                self.manager.delete(self.id)
            return
        if not self._dragging:
            return
        self._dragging = False
        self.x, self.y = self.win.winfo_x(), self.win.winfo_y()
        if self.attach_title and is_window(self.attach_hwnd):
            rect = window_rect(self.attach_hwnd)
            if rect:
                self.off_x, self.off_y = self.x - rect[0], self.y - rect[1]
        self.manager.save()

    def toggle_pin(self):
        if self.attach_title:
            self.detach()
            return
        cx = self.win.winfo_x() + self.win.winfo_width() // 2
        cy = self.win.winfo_y() + self.win.winfo_height() // 2
        found = window_at_point(cx, cy)
        if found:
            self.attach_to(*found)
        else:
            self.flash()

    # ---- actions ----------------------------------------------------------
    def rename(self):
        new = simpledialog.askstring("Rename label", "Label text:",
                                     initialvalue=self.text,
                                     parent=self.manager.root)
        if new is not None and new.strip():
            self.text = new.strip()
            self._render()
            self.manager.save()
            self.manager.refresh_list()

    def pick_colour(self):
        chosen = colorchooser.askcolor(color=self.bg, title="Label colour",
                                       parent=self.manager.root)
        if chosen and chosen[1]:
            self.bg = chosen[1]
            self._render()
            self.manager.save()
            self.manager.refresh_list()

    def cycle_colour(self):
        try:
            i = PALETTE.index(self.bg)
        except ValueError:
            i = -1
        self.bg = PALETTE[(i + 1) % len(PALETTE)]
        self._render()
        self.manager.save()
        self.manager.refresh_list()

    def resize(self, delta):
        self.size = max(8, min(72, self.size + delta))
        self._render()
        self.manager.save()

    def flash(self):
        orig = self.bg
        self.bg = "#FFFFFF"
        self._render()
        self.bg = orig
        self.win.after(150, self._render)

    def attach_dialog(self):
        res = choose_window(self.manager.root)
        if res:
            self.attach_to(*res)

    def _popup_menu(self, event):
        m = tk.Menu(self.win, tearoff=0)
        m.add_command(label="Rename", command=self.rename)
        m.add_command(label="Colour…", command=self.pick_colour)
        m.add_command(label="Next colour", command=self.cycle_colour)
        m.add_separator()
        m.add_command(label="Bigger", command=lambda: self.resize(2))
        m.add_command(label="Smaller", command=lambda: self.resize(-2))
        m.add_separator()
        if self.attach_title:
            m.add_command(label="Unpin from window", command=self.detach)
        else:
            m.add_command(label="Pin to window…", command=self.attach_dialog)
        lock = "Unlock dragging" if self.manager.locked else "Lock dragging"
        m.add_command(label=lock, command=self.manager.toggle_lock)
        m.add_separator()
        m.add_command(label="Delete", command=lambda: self.manager.delete(self.id))
        m.tk_popup(event.x_root, event.y_root)

    def to_dict(self):
        return {"id": self.id, "text": self.text, "x": self.x, "y": self.y,
                "bg": self.bg, "size": self.size, "alpha": self.alpha,
                "attach_title": self.attach_title, "off_x": self.off_x,
                "off_y": self.off_y, "session": self.session}

    def destroy(self):
        self.win.destroy()


# ---------------------------------------------------------------------------
# Window picker dialog
# ---------------------------------------------------------------------------
def choose_window(parent):
    dlg = tk.Toplevel(parent)
    dlg.title("Attach to window")
    dlg.configure(bg=BG)
    dlg.geometry("440x460")
    dlg.transient(parent)
    dlg.grab_set()

    result = {"val": None}
    rows = []

    tk.Frame(dlg, bg=ACC2, height=4).pack(fill="x")
    wrap = tk.Frame(dlg, bg=BG)
    wrap.pack(fill="both", expand=True, padx=18, pady=16)
    tk.Label(wrap, text="Pin to a window", bg=BG, fg="#ffffff",
             font=(UI_FONT, 15, "bold")).pack(anchor="w")
    tk.Label(wrap, text="The label snaps to its top-left corner and follows it.",
             bg=BG, fg=MUTED, font=(UI_FONT, 9)).pack(anchor="w", pady=(0, 12))

    card = tk.Frame(wrap, bg=CARD)
    card.pack(fill="both", expand=True)
    lb = tk.Listbox(card, bg=CARD, fg=TEXT, selectbackground=ACC2,
                    selectforeground="#0b1020", font=(UI_FONT, 10), bd=0,
                    highlightthickness=0, activestyle="none")
    lb.pack(side="left", fill="both", expand=True, padx=8, pady=8)
    sb = tk.Scrollbar(card, command=lb.yview, width=8, bg=STROKE,
                      troughcolor=CARD, bd=0, relief="flat",
                      highlightthickness=0)
    sb.pack(side="right", fill="y")
    lb.configure(yscrollcommand=sb.set)

    def populate():
        lb.delete(0, "end")
        rows.clear()
        for hwnd, title in list_windows():
            rows.append((hwnd, title))
            lb.insert("end", f"  {title if len(title) <= 56 else title[:53] + '…'}")

    def do_attach(_=None):
        sel = lb.curselection()
        if sel:
            result["val"] = rows[sel[0]]
            dlg.destroy()

    lb.bind("<Double-Button-1>", do_attach)

    btns = tk.Frame(wrap, bg=BG)
    btns.pack(fill="x", pady=(12, 0))
    RoundButton(btns, "Refresh", command=populate, bg=BG).pack(
        side="left", expand=True, fill="x", padx=(0, 4))
    RoundButton(btns, "Cancel", command=dlg.destroy, bg=BG).pack(
        side="left", expand=True, fill="x", padx=4)
    RoundButton(btns, "Attach", command=do_attach, primary=True, bg=BG).pack(
        side="left", expand=True, fill="x", padx=(4, 0))

    populate()
    parent.wait_window(dlg)
    return result["val"]


# ---------------------------------------------------------------------------
# Control panel
# ---------------------------------------------------------------------------
class Commander:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title(APP_NAME)
        self.root.geometry("380x600")
        self.root.minsize(360, 520)
        self.root.configure(bg=BG)
        try:
            self.root.iconbitmap(ICON_PATH)
        except tk.TclError:
            pass

        self.labels = {}
        self.row_widgets = {}
        self.next_id = 1
        self.locked = False
        self.selected_id = None
        self._actions = queue.Queue()
        self._tray = None

        self._build_ui()
        self.load()

        # run in the background from a system tray icon; closing the window just
        # hides it back to the tray rather than quitting.
        self.has_tray = self._setup_tray()
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        if self.has_tray:
            self.root.withdraw()
        self._tick()

    # ---- tray / background ------------------------------------------------
    def _setup_tray(self):
        try:
            import pystray
            image = make_logo_image(64)
        except Exception:
            return False

        def act(name):
            return lambda _icon=None, _item=None: self._actions.put(name)

        menu = pystray.Menu(
            pystray.MenuItem("Open Commander", act("show"), default=True),
            pystray.MenuItem("Hide", act("hide")),
            pystray.MenuItem("Quit", act("quit")),
        )
        try:
            self._tray = pystray.Icon(APP_NAME, image, "Commander", menu)
            threading.Thread(target=self._tray.run, daemon=True).start()
        except Exception:
            self._tray = None
            return False
        return True

    def _drain_actions(self):
        try:
            while True:
                a = self._actions.get_nowait()
                if a == "show":
                    self._show_panel()
                elif a == "hide":
                    self.root.withdraw()
                elif a == "quit":
                    self.quit()
        except queue.Empty:
            pass

    def _show_panel(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(250, lambda: self.root.attributes("-topmost", False))

    def _on_close(self):
        if self.has_tray:
            self.root.withdraw()   # keep running in the tray
        else:
            self.quit()

    # ---- UI ---------------------------------------------------------------
    def _build_ui(self):
        header = tk.Canvas(self.root, height=88, bg=BG, highlightthickness=0, bd=0)
        header.pack(fill="x")

        def draw_header(e=None):
            w = header.winfo_width()
            if w <= 1:
                return
            header.delete("all")
            round_hgrad(header, 0, 0, w, 88, 0, ACC1, ACC2)
            header.create_oval(w - 60, -30, w + 30, 60,
                               fill=lighten(ACC2, .12), outline="")
            header.create_oval(-20, 40, 60, 120, fill=darken(ACC1, .06),
                               outline="")
            header.create_text(22, 34, text="Commander", anchor="w",
                               fill="#ffffff", font=(UI_FONT, 20, "bold"))
            header.create_text(23, 62, text="Label anything. Float it, or pin it "
                               "to a window.", anchor="w", fill="#eaf0ff",
                               font=(UI_FONT, 9))
        header.bind("<Configure>", draw_header)

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=16, pady=(14, 16))

        add_row = tk.Frame(body, bg=BG)
        add_row.pack(fill="x")
        self.entry = RoundEntry(add_row, bg=BG, on_enter=self.add_label)
        self.entry.pack(side="left", fill="x", expand=True)
        RoundButton(add_row, "＋  Add", command=self.add_label, primary=True,
                    bg=BG, height=42).pack(side="left", padx=(8, 0))

        DragCreate(body, self, bg=BG).pack(fill="x", pady=(8, 0))

        tk.Label(body, text="YOUR LABELS", bg=BG, fg=MUTED,
                 font=(UI_FONT, 8, "bold")).pack(anchor="w", pady=(16, 6))

        border = tk.Frame(body, bg=STROKE)
        border.pack(fill="both", expand=True)
        self.list = ScrollFrame(border, bg=CARD)
        self.list.pack(fill="both", expand=True, padx=1, pady=1)

        r1 = tk.Frame(body, bg=BG)
        r1.pack(fill="x", pady=(12, 0))
        RoundButton(r1, "Rename", command=self._sel_rename, bg=BG).pack(
            side="left", expand=True, fill="x", padx=(0, 3))
        RoundButton(r1, "Colour", command=self._sel_colour, bg=BG).pack(
            side="left", expand=True, fill="x", padx=3)
        RoundButton(r1, "Delete", command=self._sel_delete, danger=True,
                    bg=BG).pack(side="left", expand=True, fill="x", padx=(3, 0))

        r2 = tk.Frame(body, bg=BG)
        r2.pack(fill="x", pady=(7, 0))
        RoundButton(r2, "Pin to window", command=self._sel_attach, primary=True,
                    bg=BG).pack(side="left", expand=True, fill="x", padx=(0, 3))
        RoundButton(r2, "Unpin", command=self._sel_detach, bg=BG).pack(
            side="left", expand=True, fill="x", padx=(3, 0))

        r3 = tk.Frame(body, bg=BG)
        r3.pack(fill="x", pady=(7, 0))
        self.lock_btn = RoundButton(r3, "Lock dragging",
                                    command=self.toggle_lock, bg=BG)
        self.lock_btn.pack(side="left", expand=True, fill="x", padx=(0, 3))
        RoundButton(r3, "—  Minimize", command=self.minimize, bg=BG).pack(
            side="left", expand=True, fill="x", padx=3)
        RoundButton(r3, "Quit", command=self.quit, bg=BG).pack(
            side="left", expand=True, fill="x", padx=(3, 0))

    # ---- label ops --------------------------------------------------------
    def add_label(self):
        text = self.entry.get().strip() or f"Label {self.next_id}"
        cx = self.root.winfo_screenwidth() // 2
        cy = self.root.winfo_screenheight() // 2
        offset = (len(self.labels) % 8) * 26
        data = {"id": self.next_id, "text": text,
                "x": cx - 60 + offset, "y": cy - 20 + offset,
                "bg": PALETTE[(self.next_id - 1) % len(PALETTE)], "size": 14}
        self.next_id += 1
        lbl = OverlayLabel(self, data)
        self.labels[lbl.id] = lbl
        self.selected_id = lbl.id
        self.entry.clear()
        self.refresh_list()
        self.save()

    def begin_drag_label(self, text):
        data = {"id": self.next_id, "text": text, "x": -2000, "y": -2000,
                "bg": PALETTE[(self.next_id - 1) % len(PALETTE)], "size": 14}
        self.next_id += 1
        lbl = OverlayLabel(self, data)
        self.labels[lbl.id] = lbl
        self.selected_id = lbl.id
        return lbl

    def finish_drag_label(self, lbl):
        lbl.x, lbl.y = lbl.win.winfo_x(), lbl.win.winfo_y()
        self.refresh_list()
        self.save()

    def _create_pinned(self, folder, hwnd, title):
        data = {"id": self.next_id, "text": folder, "x": -2000, "y": -2000,
                "bg": PALETTE[(self.next_id - 1) % len(PALETTE)], "size": 14,
                "session": True}
        self.next_id += 1
        lbl = OverlayLabel(self, data)
        self.labels[lbl.id] = lbl
        lbl.attach_to(hwnd, title)
        self.selected_id = lbl.id

    def _consume_requests(self):
        # pick up session records dropped by `Commander.exe --claude-register`
        try:
            files = [f for f in os.listdir(REQ_DIR) if f.endswith(".json")]
        except OSError:
            return
        for fn in files:
            path = os.path.join(REQ_DIR, fn)
            try:
                with open(path, encoding="utf-8") as f:
                    data = json.load(f)
            except (OSError, ValueError):
                data = None
            try:
                os.remove(path)
            except OSError:
                pass
            if not data:
                continue
            hwnd = int(data.get("hwnd") or 0)
            if not (hwnd and is_window(hwnd)):
                continue  # the terminal is already gone; nothing to stick to
            if any(l.attach_hwnd == hwnd for l in self.labels.values()):
                continue  # this window already has a label
            folder = (data.get("folder") or "session").strip() or "session"
            self._create_pinned(folder, hwnd, data.get("title") or "")

    def delete(self, label_id):
        lbl = self.labels.pop(label_id, None)
        if lbl:
            lbl.destroy()
            if self.selected_id == label_id:
                self.selected_id = None
            self.refresh_list()
            self.save()

    def toggle_lock(self):
        self.locked = not self.locked
        self.lock_btn.set_text("Unlock dragging" if self.locked else "Lock dragging")

    # ---- list -------------------------------------------------------------
    def _ordered_ids(self):
        return sorted(self.labels.keys())

    def refresh_list(self):
        for child in self.list.inner.winfo_children():
            child.destroy()
        self.row_widgets = {}
        if not self.labels:
            tk.Label(self.list.inner,
                     text="No labels yet.\nType a name above and hit Add.",
                     bg=CARD, fg=MUTED, font=(UI_FONT, 10), justify="center").pack(
                pady=36)
            return
        for lid in self._ordered_ids():
            row = LabelRow(self.list.inner, self, self.labels[lid])
            row.pack(fill="x", padx=6, pady=3)
            self.row_widgets[lid] = row

    def select(self, lid):
        self.selected_id = lid
        for row in self.row_widgets.values():
            row.refresh()
        lbl = self.labels.get(lid)
        if lbl:
            lbl.flash()

    def _selected(self):
        return self.labels.get(self.selected_id)

    def _sel_rename(self):
        lbl = self._selected()
        if lbl:
            lbl.rename()

    def _sel_colour(self):
        lbl = self._selected()
        if lbl:
            lbl.pick_colour()

    def _sel_delete(self):
        lbl = self._selected()
        if lbl:
            self.delete(lbl.id)

    def _sel_attach(self):
        lbl = self._selected()
        if lbl:
            lbl.attach_dialog()

    def _sel_detach(self):
        lbl = self._selected()
        if lbl and lbl.attach_title:
            lbl.detach()

    # ---- persistence ------------------------------------------------------
    def save(self):
        # session labels are ephemeral (tied to a live terminal) - don't persist
        payload = {"next_id": self.next_id,
                   "labels": [self.labels[i].to_dict()
                              for i in self._ordered_ids()
                              if not self.labels[i].session]}
        try:
            with open(SAVE_PATH, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
        except OSError:
            pass

    def load(self):
        if not os.path.exists(SAVE_PATH):
            self.refresh_list()
            return
        try:
            with open(SAVE_PATH, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except (OSError, ValueError):
            self.refresh_list()
            return
        self.next_id = payload.get("next_id", 1)
        for data in payload.get("labels", []):
            lbl = OverlayLabel(self, data)
            self.labels[lbl.id] = lbl
            self.next_id = max(self.next_id, lbl.id + 1)
        self.refresh_list()

    # ---- lifecycle --------------------------------------------------------
    def _tick(self):
        self._drain_actions()
        self._consume_requests()
        for lbl in list(self.labels.values()):
            try:
                if lbl.attach_title:
                    lbl.follow()
                else:
                    lbl.ensure_shown()
            except tk.TclError:
                pass
        self.root.after(100, self._tick)

    def minimize(self):
        # tuck the panel away; labels keep running (see _tick). With a tray icon
        # we hide fully to the tray, otherwise just minimize to the taskbar.
        if getattr(self, "has_tray", False):
            self.root.withdraw()
        else:
            self.root.iconify()

    def quit(self):
        self.save()
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:
                pass
        self.root.destroy()

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    if "--claude-register" in sys.argv:
        register_session()
        sys.exit(0)
    Commander().run()
