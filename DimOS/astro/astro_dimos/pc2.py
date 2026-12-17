"""PC2 end of a single SSH session. Only the standard library and bundled reader."""

from dataclasses import asdict
import json
import math
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time

from astro_a2w import open_astro

INTERNAL = "192.168.123.162"
CAMERA = "/tmp/astrodog_d455_frames.sock"
STOP = threading.Event()
WRITE_LOCK = threading.Lock()


def send(kind: str, captured: float, data: bytes = b"", **metadata) -> None:
    # Only this framing goes to stdout. A slow pipe applies backpressure; no
    # unbounded queue can turn an old capture into a stream of "live" frames.
    with WRITE_LOCK:
        head = dict(kind=kind, size=len(data), captured=captured, sent=time.monotonic(), **metadata)
        try:
            sys.stdout.buffer.write(b"A2W " + json.dumps(head, allow_nan=False).encode() + b"\n")
            if data:
                sys.stdout.buffer.write(data)
            sys.stdout.buffer.flush()
        except BrokenPipeError:
            STOP.set()


def camera() -> None:
    # FrameServer's protocol (Astro_dog/vision/shared_camera.py). Forward the
    # original BGR and aligned little-endian Z16 planes, never reopen USB.
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(3)
        sock.connect(CAMERA)
        seq = 0
        with sock.makefile("rb") as stream:
            while not STOP.is_set():
                sock.sendall(f"{seq}\n".encode())
                line = stream.readline(2048)
                if not line.endswith(b"\n"):
                    raise ValueError("bad D455 header")
                meta = json.loads(line)
                if meta.get("timeout"):
                    continue
                w, h = meta["w"], meta["h"]
                if (type(w) is not int or type(h) is not int or not 0 < w <= 1920
                        or not 0 < h <= 1080 or type(meta["seq"]) is not int or meta["seq"] <= seq):
                    raise ValueError("bad D455 dimensions or sequence")
                seq = meta["seq"]
                raw = stream.read(w * h * 5)
                if len(raw) != w * h * 5:
                    raise ValueError("short D455 frame")
                at, scale = meta["captured_monotonic"], meta["depth_scale"]
                if (0 <= time.monotonic() - at < 1 and math.isfinite(scale) and 0 < scale < 1
                        and meta.get("depth_aligned_to", "color") == "color"):
                    send("camera", at, raw, w=w, h=h, scale=scale, seq=seq)
                STOP.wait(0.15)


def microphone() -> None:
    # Passive copy of the built-in array; do not claim ALSA from the voice stack.
    group = "239.168.123.161"
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((group, 5555))
        membership = socket.inet_aton(group) + socket.inet_aton(INTERNAL)
        sock.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, membership)
        sock.settimeout(1)
        while not STOP.is_set():
            try:
                raw, addr = sock.recvfrom(16385)
            except socket.timeout:
                continue
            if addr[0] == "192.168.123.161" and raw and len(raw) <= 16384 and not len(raw) % 2:
                send("mic", time.monotonic(), raw)


def usb_mic() -> str:
    try:
        for path in Path("/proc/asound").glob("card*/usbid"):
            if path.read_text().strip().lower() == "3547:0411":
                status = (path.parent / "pcm0c/sub0/status").read_text().strip()
                return "idle" if status == "closed" else "open"
        return "not detected"
    except OSError:
        return "unknown"


def monitor(worker) -> None:
    while not STOP.is_set():
        try:
            worker()
        except (OSError, KeyError, TypeError, ValueError) as exc:
            print(f"{worker.__name__}: {exc}", file=sys.stderr)
            STOP.wait(2)


def main() -> None:
    addresses = subprocess.check_output(["ip", "-o", "-4", "addr", "show", "dev", "eth0"], text=True)
    if not any(ip.startswith(INTERNAL + "/") for ip in addresses.split()):
        sys.exit("Expected PC2 internal interface not found")
    with open_astro(source="live", interface="eth0") as reader:
        for worker in (camera, microphone):
            threading.Thread(target=monitor, args=(worker,), daemon=True).start()
        next_usb = 0
        while not STOP.is_set():
            sample = reader.get_state()
            now = time.monotonic()
            if sample.source != "live":
                raise RuntimeError("Live reader required")
            if now >= next_usb:
                usb = usb_mic()
                next_usb = now + 2
            send("state", now - (sample.age_s or 0), state=asdict(sample), hollyland=usb)
            STOP.wait(.1)


if __name__ == "__main__":
    main()
