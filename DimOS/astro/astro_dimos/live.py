"""Local DimOS sensor graph: AstroA2W Out -> isolated Zenoh -> In -> Rerun."""

import argparse
from collections import Counter
from contextlib import ExitStack
from functools import partial
from importlib.metadata import version
import math
import threading
import time

from dimos.core.module import Module
from dimos.core.stream import In
from dimos.core.transport import ZenohTransport, pZenohTransport
from dimos.protocol.service.zenohservice import ZenohSessionPool
import rerun as rr

from .source import AstroA2W
from . import view


class Monitor:
    """Only retain the latest value per input and expire it on silence."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.latest = {}
        self.counts = Counter()
        self.inputs = []

    def connect(self, source: Module, stack: ExitStack) -> None:
        pool = ZenohSessionPool()
        stack.callback(pool.close_all)
        for name, out in source.outputs.items():
            topic = f"astro/a2w/{name}"
            if hasattr(out.type, "lcm_encode"):
                transport = ZenohTransport(topic, out.type, session_pool=pool)
            else:
                transport = pZenohTransport(topic, session_pool=pool)
            config = transport.zenoh.config
            if (config.listen_endpoints != ["tcp/127.0.0.1:0"] or config.connect
                    or config.multicast or config.gossip):
                raise RuntimeError("Use run.sh to isolate the Astro transport")
            out.transport = transport
            stack.callback(transport.stop)
            inp = In(out.type, name, transport=transport)
            stack.callback(inp.subscribe(partial(self.receive, name)))
            self.inputs.append(inp)

    def receive(self, name: str, msg) -> None:
        age = 0.0
        limit = 1.0
        if name == "astro_state":
            age = msg["transport_age_s"] if msg["freshness"] == "fresh" else limit
        elif name == "gimbal_status":
            age, limit = msg["frame_age_ms"] / 1000, 2.0
        elif name in ("color_image", "depth_image", "odom", "lidar_front", "lidar_rear",
                      "microphone", "global_map", "map_pose", "map_scan"):
            stamp = msg.timestamp if name == "microphone" else msg.ts
            age = time.time() - stamp if stamp is not None else math.inf
            if name.startswith("lidar_"):
                limit = 2.0
            elif name == "global_map":
                limit = 15.0  # PC2 republishes the occupancy grid about every 10 seconds.
        with self.lock:
            if not 0 <= age < limit:
                self.latest.pop(name, None)
                return
            self.counts[name] += 1
            self.latest[name] = (time.monotonic() + limit - age, msg)

    def snapshot(self, now: float) -> tuple[dict, Counter]:
        with self.lock:
            self.latest = {k: entry for k, entry in self.latest.items() if now < entry[0]}
            current = {name: msg for name, (_, msg) in self.latest.items()}
            counts = self.counts.copy()
        if "astro_state" not in current:
            for name in ("position", "velocity", "odom"):
                current.pop(name, None)
        return current, counts


def watch(source: AstroA2W, monitor: Monitor, seconds: int, headless: bool, stack: ExitStack) -> None:
    print("Enter the PC2 password in the Astro sign-in window. Ctrl+C stops the session.", flush=True)
    deadline = time.monotonic() + 150
    while not source.done.wait(.05):
        if monitor.snapshot(time.monotonic())[1]:
            break
        if time.monotonic() > deadline:
            raise TimeoutError("No live input after 150 seconds")
    if source.done.is_set():
        raise RuntimeError(source.error or "No input from PC2")
    if not headless:
        win, server = stack.enter_context(view.viewer())
        print("Opening Windows Rerun. Close the viewer to disconnect.", flush=True)
    start = last_input = time.monotonic()
    last_draw = last_report = -1.0
    seen = Counter()
    visible = set()
    with (view.LOGS / "astro-live.log").open("w") as log:
        try:
            while not source.done.wait(.025):
                now = time.monotonic()
                elapsed = now - start
                current, counts = monitor.snapshot(now)
                if any(k in current for k in ("astro_state", "microphone", "color_image")):
                    last_input = now
                if now - last_input > 10:
                    raise TimeoutError("PC2 sensor input stalled")
                if not headless:
                    if win.poll() is not None:
                        if win.returncode:
                            raise RuntimeError(f"Viewer exited. Check {view.LOGS}/astro-viewer.log")
                        break
                    if server.poll() is not None:
                        raise RuntimeError("Rerun proxy disconnected")
                    rr.set_time("live", duration=elapsed)
                    for key in visible - current.keys():
                        if key in view.PATHS:
                            rr.log(view.PATHS[key], rr.Clear(recursive=True))
                    for key, msg in current.items():
                        if counts[key] != seen[key]:
                            view.render(key, msg)
                    visible, seen = set(current), counts
                    if elapsed - last_draw >= .25:
                        rr.log("status", rr.TextDocument(view.status(current, elapsed),
                                                        media_type=rr.MediaType.MARKDOWN))
                        last_draw = elapsed
                if elapsed - last_report >= (1 if last_report < 2 else 5):
                    state = current.get("astro_state", {})
                    received = " ".join(f"{k}={counts[k]}" if k in current else f"{k}=--"
                                        for k in source.outputs)
                    line = (f"{elapsed:6.1f}s  {state.get('mode_name', 'waiting')}  "
                            f"error={state.get('error_code', '--')}  {received}")
                    print(line, flush=True)
                    print(line, file=log, flush=True)
                    last_report = elapsed
                if seconds and elapsed >= seconds:
                    if not counts["astro_state"]:
                        raise RuntimeError("No fresh DDS readings during the check")
                    break
            if source.error:
                raise RuntimeError(source.error)
        finally:
            if not headless and win.poll() is None:
                rr.set_time("live", duration=time.monotonic() - start)
                for path in view.PATHS.values():
                    rr.log(path, rr.Clear(recursive=True))
                rr.log("status", rr.TextDocument(view.status({}, 0, disconnected=True),
                                                media_type=rr.MediaType.MARKDOWN))
                rr.get_global_data_recording().flush(timeout_sec=1)
            print("Disconnected.", file=log, flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Live Astro A2-W sensor monitor")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--seconds", type=int, default=0, help="Stop after N seconds (0: until closed)")
    args = parser.parse_args()
    if args.seconds < 0:
        parser.error("--seconds must be nonnegative")
    print(f"Astro A2-W  |  DimOS {version('dimos')}  |  read-only", flush=True)
    try:
        with ExitStack() as stack:
            source, monitor = AstroA2W(), Monitor()
            monitor.connect(source, stack)
            stack.callback(source.stop)
            source.start()
            watch(source, monitor, args.seconds, args.headless, stack)
    except KeyboardInterrupt:
        pass
    except (RuntimeError, OSError) as exc:
        raise SystemExit(str(exc)) from exc
    print("Astro monitor stopped.")


if __name__ == "__main__":
    main()
