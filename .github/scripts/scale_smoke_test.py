"""Run the built viewer against a minimal VNC server with a Retina-sized
desktop, and check that all of it is visible and the mouse lands correctly."""

import ctypes
import os
import socket
import struct
import subprocess
import sys
import threading
import time
import winreg
from ctypes import wintypes

from PIL import ImageGrab

WIDTH, HEIGHT = 3024, 1964
# Top left, top right, bottom left, bottom right (RGB)
COLOURS = [(220, 40, 40), (40, 180, 40), (40, 80, 220), (230, 200, 30)]

pointer = []
buttons = []
greeting = [b"RFB 003.008\n"]


def frame():
    def half(rgb, n):
        return bytes((rgb[2], rgb[1], rgb[0], 0)) * n

    top = half(COLOURS[0], WIDTH // 2) + half(COLOURS[1], WIDTH // 2)
    bottom = half(COLOURS[2], WIDTH // 2) + half(COLOURS[3], WIDTH // 2)
    return top * (HEIGHT // 2) + bottom * (HEIGHT // 2)


def serve(listener):
    conn, _ = listener.accept()
    f = conn.makefile("rb")

    def read(n):
        data = f.read(n)
        if len(data) != n:
            raise ConnectionError("viewer disconnected")
        return data

    conn.sendall(greeting[0])
    read(12)
    conn.sendall(bytes((1, 1)))          # one security type: None
    read(1)
    conn.sendall(struct.pack(">I", 0))   # security result: OK
    read(1)                              # ClientInit
    pf = struct.pack(">BBBBHHHBBB3x", 32, 24, 0, 1, 255, 255, 255, 16, 8, 0)
    conn.sendall(struct.pack(">HH", WIDTH, HEIGHT) + pf +
                 struct.pack(">I", 4) + b"test")

    sent = False
    while True:
        kind = read(1)[0]
        if kind == 0:                    # SetPixelFormat
            fmt = read(19)[3:]
            print("viewer pixel format:", fmt.hex())
        elif kind == 2:                  # SetEncodings
            count = struct.unpack(">xH", read(3))[0]
            read(4 * count)
        elif kind == 3:                  # FramebufferUpdateRequest
            read(9)
            if not sent:
                conn.sendall(struct.pack(">BxHHHHHi", 0, 1, 0, 0,
                                         WIDTH, HEIGHT, 0) + frame())
                sent = True
        elif kind == 4:                  # KeyEvent
            read(7)
        elif kind == 5:                  # PointerEvent
            mask, x, y = struct.unpack(">BHH", read(5))
            pointer.append((x, y))
            buttons.append(mask)
        elif kind == 6:                  # ClientCutText
            length = struct.unpack(">3xi", read(7))[0]
            read(abs(length))
        else:
            raise ValueError("unexpected message %d" % kind)


user32 = ctypes.windll.user32
user32.SetProcessDPIAware()


def find_window(pid):
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        title = ctypes.create_unicode_buffer(200)
        user32.GetWindowTextW(hwnd, title, 200)
        if (owner.value == pid and user32.IsWindowVisible(hwnd)
                and title.value.startswith("test")):
            found.append(hwnd)
        return True

    user32.EnumWindows(visit, 0)
    return found[0] if found else None


def client_area(hwnd):
    rect = wintypes.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    origin = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(origin))
    return origin.x, origin.y, rect.right, rect.bottom


def diagnose(hwnd, viewer, shots, tag):
    result = ctypes.c_size_t()
    answered = user32.SendMessageTimeoutW(hwnd, 0, 0, 0, 2, 3000,
                                          ctypes.byref(result))
    print(tag, "alive:", viewer.poll() is None,
          "answers messages:", bool(answered),
          "hung:", bool(user32.IsHungAppWindow(hwnd)),
          "client:", client_area(hwnd))
    time.sleep(3)
    ImageGrab.grab().save(os.path.join(shots, tag + "-later.png"))
    user32.RedrawWindow(hwnd, None, None, 0x0001 | 0x0004 | 0x0100)
    time.sleep(2)
    ImageGrab.grab().save(os.path.join(shots, tag + "-forced.png"))


def double_click_title(hwnd):
    left, top, _, _ = client_area(hwnd)
    user32.SetCursorPos(left + 150, top - 12)
    time.sleep(1)
    for event in (2, 4, 2, 4):           # left button down, up, twice
        user32.mouse_event(event, 0, 0, 0, 0)
        time.sleep(0.05)


def check(hwnd, shot_path):
    left, top, cw, ch = client_area(hwnd)
    if cw * HEIGHT > ch * WIDTH:
        sw, sh = WIDTH * ch // HEIGHT, ch
    else:
        sw, sh = cw, HEIGHT * cw // WIDTH
    x0, y0 = left + (cw - sw) // 2, top + (ch - sh) // 2
    print("window %dx%d, expected view %dx%d" % (cw, ch, sw, sh))

    user32.SetCursorPos(left + cw // 2, top + ch // 2)
    time.sleep(5)        # let the on screen tip fade
    shot = ImageGrab.grab().convert("RGB")
    shot.save(shot_path)

    spots = [(0.03, 0.03), (0.97, 0.03), (0.03, 0.97), (0.97, 0.97)]
    for (fx, fy), want in zip(spots, COLOURS):
        got = shot.getpixel((x0 + int(sw * fx), y0 + int(sh * fy)))
        assert all(abs(a - b) <= 8 for a, b in zip(got, want)), \
            "at %s: got %s, wanted %s" % ((fx, fy), got, want)

    for px, py, want in [(1, 1, (0, 0)),
                         (sw // 2, sh // 2, (WIDTH // 2, HEIGHT // 2)),
                         (sw - 2, sh - 2, (WIDTH - 1, HEIGHT - 1))]:
        pointer.clear()
        user32.SetCursorPos(x0 + px, y0 + py)
        time.sleep(1)
        assert pointer, "no pointer event received"
        got = pointer[-1]
        print("mouse at view", (px, py), "-> remote", got)
        assert abs(got[0] - want[0]) <= 12 and abs(got[1] - want[1]) <= 12, \
            "pointer: got %s, wanted about %s" % (got, want)


WHEEL, HWHEEL = 0x0800, 0x1000
WHEEL_UP, WHEEL_DOWN, WHEEL_RIGHT = 1 << 3, 1 << 4, 1 << 6


def system_parameter(action):
    value = ctypes.c_uint()
    user32.SystemParametersInfoW(action, 0, ctypes.byref(value), 0)
    return value.value


def scroll(hwnd, flag, deltas, bit, want, what, gap=0.3):
    """Turn the wheel and count the presses of each wheel button received."""
    left, top, cw, ch = client_area(hwnd)
    user32.SetForegroundWindow(hwnd)
    user32.SetCursorPos(left + cw // 2, top + ch // 2)
    time.sleep(1)
    buttons.clear()
    for delta in deltas:
        user32.mouse_event(flag, 0, 0, delta, 0)
        time.sleep(gap)
    time.sleep(1.5)
    seen = list(buttons)
    presses = {b: sum(1 for old, new in zip([0] + seen, seen)
                      if new & b and not old & b)
               for b in (1 << 3, 1 << 4, 1 << 5, 1 << 6)}
    print("%s: %d steps (wanted %d)" % (what, presses[bit], want))
    assert presses[bit] == want, "%s: %s" % (what, presses)
    assert sum(presses.values()) == want, "%s: stray steps %s" % (what, presses)


def key(*codes):
    for code in codes:
        user32.keybd_event(code, 0, 0, 0)
    for code in reversed(codes):
        user32.keybd_event(code, 0, 2, 0)
    time.sleep(0.5)


def saved_wheel_steps():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\TigerVNC\vncviewer") as handle:
            return winreg.QueryValueEx(handle, "WheelSteps")[0]
    except FileNotFoundError:
        return None


def launch(exe, log, extra=()):
    # A bare PATH shows up any DLL missing from the package
    env = dict(os.environ, PATH=os.environ["SystemRoot"] + r"\System32")
    viewer = subprocess.Popen([os.path.abspath(exe), "-SecurityTypes=None",
                               "-ReconnectOnError=0",
                               "-Log=*:stderr:30", *extra,
                               "127.0.0.1::5999"],
                              env=env, stdout=log, stderr=log)
    for _ in range(30):
        time.sleep(1)
        assert viewer.poll() is None, "viewer exited: %s" % viewer.returncode
        hwnd = find_window(viewer.pid)
        if hwnd:
            user32.SetForegroundWindow(hwnd)
            time.sleep(3)
            return viewer, hwnd
    raise AssertionError("viewer window not found")


def check_scrolling(exe, log, shots, viewer, hwnd):
    lines, chars = system_parameter(0x68), system_parameter(0x6C)

    scroll(hwnd, WHEEL, [-120], WHEEL_DOWN, lines, "one notch down")
    scroll(hwnd, WHEEL, [120], WHEEL_UP, lines, "one notch up")
    scroll(hwnd, WHEEL, [-360], WHEEL_DOWN, 3 * lines, "fast spin")
    scroll(hwnd, WHEEL, [-40, -40, -40], WHEEL_DOWN, lines, "fine wheel")
    scroll(hwnd, HWHEEL, [120], WHEEL_RIGHT, chars, "sideways")

    user32.SystemParametersInfoW(0x69, 7, None, 0)
    try:
        scroll(hwnd, WHEEL, [-120], WHEEL_DOWN, 7, "Windows set to 7 lines")
    finally:
        user32.SystemParametersInfoW(0x69, lines, None, 0)

    # Pick "10 steps per notch" from the context menu with the keyboard
    ctrl, alt, down, right, enter = 0x11, 0x12, 0x28, 0x27, 0x0D
    key(ctrl, alt, ord("M"))
    for _ in range(6):
        key(down)
    key(right)
    for _ in range(3):
        key(down)
    ImageGrab.grab().save(os.path.join(shots, "4-menu.png"))
    key(enter)
    assert saved_wheel_steps() == 10, "saved: %s" % saved_wheel_steps()
    scroll(hwnd, WHEEL, [-120], WHEEL_DOWN, 10, "menu set to 10")

    viewer.kill()
    viewer.wait()
    viewer, hwnd = launch(exe, log)
    try:
        scroll(hwnd, WHEEL, [-120], WHEEL_DOWN, 10, "after restarting")
    finally:
        viewer.kill()
        viewer.wait()

    # macOS announces itself as 3.889 and needs many more steps
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\TigerVNC\vncviewer",
                        0, winreg.KEY_SET_VALUE) as handle:
        winreg.DeleteValue(handle, "WheelSteps")
    greeting[0] = b"RFB 003.889\n"
    viewer, hwnd = launch(exe, log)

    def mac(n):
        return (n * 42 + 2) // 5

    def spun(n):
        return (mac(n) * 13 + 5) // 10

    try:
        scroll(hwnd, WHEEL, [-120], WHEEL_DOWN, mac(lines), "Mac, one notch")
        scroll(hwnd, WHEEL, [360], WHEEL_UP, 3 * spun(lines), "Mac, fast spin")
        # Only notches that follow closely on another are boosted
        scroll(hwnd, WHEEL, [-120] * 5, WHEEL_DOWN,
               mac(lines) + 4 * spun(lines), "Mac, quick notches", gap=0.02)
        scroll(hwnd, WHEEL, [-120] * 3, WHEEL_DOWN, 3 * mac(lines),
               "Mac, slow notches")
        scroll(hwnd, HWHEEL, [120], WHEEL_RIGHT, mac(chars), "Mac, sideways")
        user32.SystemParametersInfoW(0x69, 5, None, 0)
        try:
            scroll(hwnd, WHEEL, [-120], WHEEL_DOWN, 42, "Mac, 5 lines")
        finally:
            user32.SystemParametersInfoW(0x69, lines, None, 0)
    finally:
        viewer.kill()
        viewer.wait()


def serve_forever(listener):
    while True:
        try:
            serve(listener)
        except (ConnectionError, OSError):
            pass


def main():
    exe, shots = sys.argv[1], sys.argv[2]
    os.makedirs(shots, exist_ok=True)

    listener = socket.create_server(("127.0.0.1", 5999))
    threading.Thread(target=serve_forever, args=(listener,),
                     daemon=True).start()

    log = open(os.path.join(shots, "viewer.log"), "w")
    viewer, hwnd = launch(exe, log)
    try:
        check(hwnd, os.path.join(shots, "1-initial.png"))

        user32.MoveWindow(hwnd, 20, 20, 560, 640, True)
        check(hwnd, os.path.join(shots, "2-narrow.png"))

        double_click_title(hwnd)         # maximise, as a person would
        time.sleep(2)
        assert user32.IsZoomed(hwnd), "window did not maximise"
        check(hwnd, os.path.join(shots, "3-maximised.png"))

        check_scrolling(exe, log, shots, viewer, hwnd)
        print("PASS")
    except Exception:
        ImageGrab.grab().save(os.path.join(shots, "failure.png"))
        if viewer.poll() is None:
            diagnose(hwnd, viewer, shots, "failure")
        log.flush()
        with open(log.name) as f:
            print("".join(f.readlines()[-30:]))
        raise
    finally:
        viewer.kill()


main()
