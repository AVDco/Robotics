"""Run with python3 -m astro_a2w from the workspace root."""

import argparse
from dataclasses import asdict
import json
from time import monotonic, sleep

from . import AstroState, open_astro
from .samples import FRAMES


def _text(state: AstroState) -> str:
    label = "SYNTHETIC REPLAY" if state.source == "replay" else "LIVE"
    if state.freshness == "unavailable":
        return f"[{label}] unavailable | no usable telemetry"
    mode = "unknown" if state.mode is None else f"{state.mode_name or 'unknown'} ({state.mode})"
    error = "unknown" if state.error_code is None else str(state.error_code)
    status = "stale, last known" if state.freshness == "stale" else "fresh"
    return (
        f"[{label}] {status} ({state.age_s:.2f}s old) | mode: {mode}"
        f" | position: {state.position or 'unknown'} | velocity: {state.velocity or 'unknown'}"
        f" | error code: {error}"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Read Astro's state (default: synthetic replay).", allow_abbrev=False
    )
    parser.add_argument(
        "--live", action="store_true", help="subscribe to real telemetry until Ctrl+C"
    )
    parser.add_argument("--interface", help="network interface, required with --live")
    parser.add_argument("--json", action="store_true", help="print one JSON object per line")
    args = parser.parse_args()
    source = "live" if args.live else "replay"
    try:
        with open_astro(source=source, interface=args.interface) as astro:
            # Replay covers the entire example once. Live polling also reports silence.
            replay_end = monotonic() + FRAMES[-1][0]
            while True:
                last_tick = not args.live and monotonic() >= replay_end
                state = astro.get_state()
                line = json.dumps(asdict(state), allow_nan=False) if args.json else _text(state)
                print(line, flush=True)
                if last_tick:
                    break
                sleep(0.5)
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
