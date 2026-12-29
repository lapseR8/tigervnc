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
from ctypes import wintypes

from PIL import ImageGrab

WIDTH, HEIGHT = 3024, 1964
# Top left, top right, bottom left, bottom right (RGB)
COLOURS = [(220, 40, 40), (40, 180, 40), (40, 80, 220), (230, 200, 30)]

pointer = []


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

    conn.sendall(b"RFB 003.008\n")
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
            _, x, y = struct.unpack(">BHH", read(5))
            pointer.append((x, y))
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


def main():
    exe, shots = sys.argv[1], sys.argv[2]
    os.makedirs(shots, exist_ok=True)

    scaling = "0" if "--no-scaling" in sys.argv else "1"
    listener = socket.create_server(("127.0.0.1", 5999))
    threading.Thread(target=serve, args=(listener,), daemon=True).start()

    # A bare PATH shows up any DLL missing from the package
    env = dict(os.environ, PATH=os.environ["SystemRoot"] + r"\System32")
    log = open(os.path.join(shots, "viewer-%s.log" % scaling), "w")
    viewer = subprocess.Popen([os.path.abspath(exe), "-SecurityTypes=None",
                               "-ReconnectOnError=0", "-RemoteResize=0",
                               "-ScaleToWindow=" + scaling,
                               "-Log=*:stderr:100", "127.0.0.1::5999"],
                              env=env, stdout=log, stderr=log)
    try:
        hwnd = None
        for _ in range(30):
            time.sleep(1)
            assert viewer.poll() is None, "viewer exited: %s" % viewer.returncode
            hwnd = find_window(viewer.pid)
            if hwnd:
                break
        assert hwnd, "viewer window not found"
        user32.SetForegroundWindow(hwnd)

        if scaling == "0":
            time.sleep(3)
            user32.MoveWindow(hwnd, 20, 20, 560, 640, True)
            time.sleep(3)
            user32.ShowWindow(hwnd, 3)
            time.sleep(5)
            ImageGrab.grab().save(os.path.join(shots, "unscaled-max.png"))
            diagnose(hwnd, viewer, shots, "unscaled")
            return

        check(hwnd, os.path.join(shots, "1-initial.png"))

        user32.MoveWindow(hwnd, 20, 20, 560, 640, True)
        check(hwnd, os.path.join(shots, "2-narrow.png"))

        user32.ShowWindow(hwnd, 3)       # maximise
        check(hwnd, os.path.join(shots, "3-maximised.png"))
        print("PASS")
    except Exception:
        ImageGrab.grab().save(os.path.join(shots, "failure.png"))
        if hwnd:
            diagnose(hwnd, viewer, shots, "failure")
        log.flush()
        with open(log.name) as f:
            print("".join(f.readlines()[-30:]))
        raise
    finally:
        viewer.kill()


main()
