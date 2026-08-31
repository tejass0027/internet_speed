"""
Global hotkey internet speed tester.

Ctrl+Alt+I         -> quick test (~10-15s, small sample, good estimate)
Ctrl+Alt+Shift+I   -> full test (~1-2 min, the standard speedtest-cli
                       measurement, more accurate on fast connections)

Runs quietly in the background. To stop it, use Task Manager
and end the "pythonw.exe" (or "python.exe") process running this script.
"""

import math
import os
import socket
import sys
import threading
import traceback
import tkinter as tk

# Bounds otherwise-unbounded blocking network calls (e.g. a stalled
# connection with no data) so a flaky network fails within a fixed time
# instead of hanging forever with no feedback to the user.
socket.setdefaulttimeout(15)

# When frozen by PyInstaller (onefile), __file__ points inside a temp
# extraction folder that gets wiped on exit, taking any log with it.
# Use the actual exe's directory instead so logs survive.
if getattr(sys, "frozen", False):
    _base_dir = os.path.dirname(sys.executable)
else:
    _base_dir = os.path.dirname(os.path.abspath(__file__))
_LOG_PATH = os.path.join(_base_dir, "crash.log")


def _log_exception(*exc_info):
    try:
        with open(_LOG_PATH, "a") as f:
            traceback.print_exception(*exc_info, file=f)
    except Exception:
        pass


sys.excepthook = lambda *exc_info: _log_exception(*exc_info)
threading.excepthook = lambda args: _log_exception(args.exc_type, args.exc_value, args.exc_traceback)

# When launched via pythonw.exe (no console, e.g. from a Startup shortcut),
# sys.stdout/stderr are None. Patch them *before* importing anything that
# touches sys.stdout at import time (the speedtest module does).
if sys.stdout is None:
    sys.stdout = open("nul", "w")
if sys.stderr is None:
    sys.stderr = open("nul", "w")

try:
    import keyboard
    import speedtest
except Exception:
    _log_exception(*sys.exc_info())
    raise

HOTKEY = "ctrl+alt+i"
HOTKEY_FULL = "ctrl+alt+shift+i"

# ---- palette ----------------------------------------------------------
BG = "#161618"
BORDER = "#2a2a2e"
TRACK = "#28282c"
ACCENT = "#3ddc97"
TEXT_PRIMARY = "#f2f2f3"
TEXT_SECONDARY = "#8b8b90"
TEXT_MUTED = "#5c5c60"
ERROR = "#ef5350"

# ---- ring geometry ------------------------------------------------------
RING_SIZE = 210
RING_WIDTH = 12
CX = CY = RING_SIZE // 2
R = RING_SIZE // 2 - RING_WIDTH
TIERS = [10, 25, 50, 100, 250, 500, 1000, 2000]

root = tk.Tk()
root.withdraw()  # keep a hidden root window alive for the Tk event loop

popup = None
canvas = None
status_lbl = None
ping_val_lbl = None
up_val_lbl = None
readout_id = None
unit_id = None
gauge_max = 100
idle_state = {"running": False, "angle": 0}
drag_state = {"x": 0, "y": 0}
current_request = {"id": 0}
QUICK_TIMEOUT_MS = 30_000
FULL_TIMEOUT_MS = 150_000


def polar(angle_deg, radius, cx=CX, cy=CY):
    rad = math.radians(angle_deg)
    return cx + radius * math.cos(rad), cy - radius * math.sin(rad)


def next_tier(value):
    for t in TIERS:
        if value <= t * 0.85:
            return t
    return TIERS[-1]


def draw_track():
    canvas.delete("track")
    bbox = (CX - R, CY - R, CX + R, CY + R)
    canvas.create_oval(bbox, outline=TRACK, width=RING_WIDTH, tags="track")


def draw_progress(fraction, color=ACCENT):
    canvas.delete("progress")
    fraction = max(0.0, min(fraction, 1.0))
    if fraction <= 0:
        return
    bbox = (CX - R, CY - R, CX + R, CY + R)
    extent = -fraction * 360
    canvas.create_arc(bbox, start=90, extent=extent, style="arc",
                       width=RING_WIDTH, outline=color, tags="progress")
    # rounded cap at the leading edge
    end_angle = 90 + extent
    x, y = polar(end_angle, R)
    r = RING_WIDTH / 2
    canvas.create_oval(x - r, y - r, x + r, y + r, fill=color, outline="", tags="progress")
    if fraction < 1.0:
        x0, y0 = polar(90, R)
        canvas.create_oval(x0 - r, y0 - r, x0 + r, y0 + r, fill=color, outline="", tags="progress")


def draw_spinner(angle):
    canvas.delete("progress")
    bbox = (CX - R, CY - R, CX + R, CY + R)
    canvas.create_arc(bbox, start=angle, extent=70, style="arc",
                       width=RING_WIDTH, outline=ACCENT, tags="progress")
    for a in (angle, angle + 70):
        x, y = polar(a, R)
        r = RING_WIDTH / 2
        canvas.create_oval(x - r, y - r, x + r, y + r, fill=ACCENT, outline="", tags="progress")


def set_readout(value_text, unit_text=None):
    canvas.itemconfig(readout_id, text=value_text)
    if unit_text is not None:
        canvas.itemconfig(unit_id, text=unit_text)


def start_idle_animation():
    idle_state["running"] = True
    idle_state["angle"] = 90

    def frame():
        if not idle_state["running"]:
            return
        draw_spinner(idle_state["angle"])
        idle_state["angle"] = (idle_state["angle"] - 8) % 360
        canvas.after(30, frame)

    frame()


def stop_idle_animation():
    idle_state["running"] = False


def animate_to(target, max_value, duration=900, steps=40, on_done=None):
    def ease_out_cubic(t):
        return 1 - (1 - t) ** 3

    step_n = {"n": 0}

    def frame():
        t = step_n["n"] / steps
        eased = ease_out_cubic(min(t, 1))
        val = target * eased
        draw_progress(val / max_value if max_value else 0)
        set_readout(f"{val:.1f}")
        step_n["n"] += 1
        if step_n["n"] <= steps:
            canvas.after(duration // steps, frame)
        elif on_done:
            on_done()

    frame()


def start_move(event):
    drag_state["x"] = event.x
    drag_state["y"] = event.y


def do_move(event):
    x = popup.winfo_x() + (event.x - drag_state["x"])
    y = popup.winfo_y() + (event.y - drag_state["y"])
    popup.geometry(f"+{x}+{y}")


active_quick = {"quick": True}


def build_popup(quick=True):
    global popup, canvas, status_lbl, ping_val_lbl, up_val_lbl, readout_id, unit_id, gauge_max

    popup = tk.Toplevel(root)
    popup.overrideredirect(True)
    popup.attributes("-topmost", True)
    popup.configure(bg=BORDER)

    width, height = 280, 320
    x = popup.winfo_screenwidth() - width - 32
    y = 32
    popup.geometry(f"{width}x{height}+{x}+{y}")

    card = tk.Frame(popup, bg=BG)
    card.pack(fill="both", expand=True, padx=1, pady=1)

    header = tk.Frame(card, bg=BG)
    header.pack(fill="x", pady=(14, 0), padx=16)
    header.bind("<ButtonPress-1>", start_move)
    header.bind("<B1-Motion>", do_move)

    title = tk.Label(header, text="INTERNET SPEED", font=("Segoe UI", 9, "bold"),
                      fg=TEXT_MUTED, bg=BG)
    title.pack(side="left")
    title.bind("<ButtonPress-1>", start_move)
    title.bind("<B1-Motion>", do_move)

    close_btn = tk.Label(header, text="✕", font=("Segoe UI", 10), fg=TEXT_MUTED, bg=BG,
                          cursor="hand2")
    close_btn.pack(side="right")
    close_btn.bind("<Button-1>", lambda e: (stop_idle_animation(), popup.destroy()))
    close_btn.bind("<Enter>", lambda e: close_btn.config(fg=TEXT_PRIMARY))
    close_btn.bind("<Leave>", lambda e: close_btn.config(fg=TEXT_MUTED))

    retest_btn = tk.Label(header, text="⟳", font=("Segoe UI", 11), fg=TEXT_MUTED, bg=BG,
                           cursor="hand2")
    retest_btn.pack(side="right", padx=(0, 10))
    retest_btn.bind("<Button-1>", lambda e: start_test(active_quick["quick"]))
    retest_btn.bind("<Enter>", lambda e: retest_btn.config(fg=TEXT_PRIMARY))
    retest_btn.bind("<Leave>", lambda e: retest_btn.config(fg=TEXT_MUTED))

    status_lbl = tk.Label(card, text="", font=("Segoe UI", 9), fg=TEXT_SECONDARY, bg=BG)
    status_lbl.pack(pady=(2, 0))

    canvas = tk.Canvas(card, width=RING_SIZE, height=RING_SIZE, bg=BG, highlightthickness=0)
    canvas.pack(pady=(10, 4))

    draw_track()
    readout_id = canvas.create_text(CX, CY - 6, text="0.0", fill=TEXT_PRIMARY,
                                     font=("Segoe UI", 30, "bold"))
    unit_id = canvas.create_text(CX, CY + 24, text="Mbps down", fill=TEXT_SECONDARY,
                                  font=("Segoe UI", 10))

    tk.Frame(card, bg=BORDER, height=1).pack(fill="x", padx=20, pady=(6, 0))

    stats = tk.Frame(card, bg=BG)
    stats.pack(fill="x", pady=(14, 16), padx=24)
    stats.columnconfigure(0, weight=1)
    stats.columnconfigure(1, weight=1)

    ping_col = tk.Frame(stats, bg=BG)
    ping_col.grid(row=0, column=0, sticky="w")
    tk.Label(ping_col, text="PING", font=("Segoe UI", 8, "bold"), fg=TEXT_MUTED, bg=BG).pack(anchor="w")
    ping_val_lbl = tk.Label(ping_col, text="--", font=("Segoe UI", 13), fg=TEXT_PRIMARY, bg=BG)
    ping_val_lbl.pack(anchor="w")

    up_col = tk.Frame(stats, bg=BG)
    up_col.grid(row=0, column=1, sticky="e")
    tk.Label(up_col, text="UPLOAD", font=("Segoe UI", 8, "bold"), fg=TEXT_MUTED, bg=BG).pack(anchor="e")
    up_val_lbl = tk.Label(up_col, text="--", font=("Segoe UI", 13), fg=TEXT_PRIMARY, bg=BG)
    up_val_lbl.pack(anchor="e")


def _is_stale(request_id):
    return current_request["id"] != request_id or popup is None or not popup.winfo_exists()


def run_speed_test(quick=True, request_id=0):
    try:
        st = speedtest.Speedtest()
        st.get_best_server()

        if quick:
            # Full speedtest-cli tests 10 file sizes x several repeats each
            # way, which can transfer hundreds of MB and take 20-60s+. Trim
            # to the smallest few sizes with fewer repeats for a quick read.
            st.config["sizes"]["download"] = st.config["sizes"]["download"][:4]
            st.config["counts"]["download"] = 2
            st.config["sizes"]["upload"] = st.config["sizes"]["upload"][:4]
            st.config["counts"]["upload"] = 2
            # upload() waits for exactly config['upload_max'] requests to
            # finish; it must match the trimmed sizes/counts or it hangs.
            st.config["upload_max"] = st.config["counts"]["upload"] * len(st.config["sizes"]["upload"])

        down = st.download() / 1_000_000
        up = st.upload() / 1_000_000
        ping = st.results.ping

        def show_results():
            global gauge_max
            if _is_stale(request_id):
                return
            stop_idle_animation()
            status_lbl.config(text="")
            ping_val_lbl.config(text=f"{ping:.0f} ms")
            up_val_lbl.config(text=f"{up:.1f} Mbps")

            gauge_max = next_tier(down)
            set_readout("0.0", "Mbps down")
            animate_to(down, gauge_max)

        root.after(0, show_results)
    except Exception:
        def show_error():
            if _is_stale(request_id):
                return
            stop_idle_animation()
            canvas.delete("progress")
            status_lbl.config(text="Couldn't reach a test server", fg=ERROR)
            set_readout("--", "Mbps down")

        root.after(0, show_error)


def check_timeout(request_id):
    if _is_stale(request_id):
        return
    stop_idle_animation()
    canvas.delete("progress")
    status_lbl.config(text="Taking too long - check your connection", fg=ERROR)
    set_readout("--", "Mbps down")


def start_test(quick=True):
    global gauge_max
    active_quick["quick"] = quick

    stop_idle_animation()
    current_request["id"] += 1
    request_id = current_request["id"]

    status_lbl.config(text="Quick test..." if quick else "Full test...", fg=TEXT_SECONDARY)
    ping_val_lbl.config(text="--")
    up_val_lbl.config(text="--")
    gauge_max = 100
    set_readout("0.0", "Mbps down")
    start_idle_animation()

    threading.Thread(target=run_speed_test, args=(quick, request_id), daemon=True).start()

    timeout_ms = QUICK_TIMEOUT_MS if quick else FULL_TIMEOUT_MS
    root.after(timeout_ms, lambda: check_timeout(request_id))


def open_popup(quick=True):
    global popup
    if popup is not None and popup.winfo_exists():
        popup.lift()
        start_test(quick)
        return

    build_popup(quick)
    start_test(quick)


def on_hotkey(quick):
    root.after(0, lambda: open_popup(quick))


# Two separate hotkeys - the `keyboard` library requires an exact set of
# held keys, so a single "ctrl+alt+i" registration never fires while Shift
# is also down, and vice versa.
keyboard.add_hotkey(HOTKEY, lambda: on_hotkey(True))
keyboard.add_hotkey(HOTKEY_FULL, lambda: on_hotkey(False))

print(f"Speed test shortcut active. Press {HOTKEY.upper()} for a quick check,")
print(f"or {HOTKEY_FULL.upper()} for the full precise test.")

try:
    root.mainloop()
except Exception:
    _log_exception(*sys.exc_info())
