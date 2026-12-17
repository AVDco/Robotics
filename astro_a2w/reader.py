"""Offline replay and explicitly selected, subscriber-only SDK access."""

from collections.abc import Iterator
from contextlib import contextmanager
import math
import re
from threading import Lock
from time import monotonic

from .samples import FRAMES
from .state import AstroState, Source, snapshot

_TOPIC = "rt/lf/sportmodestate"
_factory_lock = Lock()
_bound_interface: str | None = None


class AstroReader:
    """Use open_astro() to obtain a reader. get_state() never waits for a packet."""

    def __init__(self, source: Source, stale_after_s: float):
        self._source = source
        self._stale_after_s = stale_after_s
        self._start = monotonic()
        self._lock = Lock()
        self._last: tuple[float, object] | None = None

    def _receive(self, message: object) -> None:
        # The SDK calls this from a DDS thread. Keep receipt time and payload together.
        with self._lock:
            self._last = (monotonic(), message)

    def get_state(self) -> AstroState:
        """Return the latest sample, aging it from receipt rather than the last poll."""
        if self._source == "replay":
            now = monotonic() - self._start
            last = next((frame for frame in reversed(FRAMES) if frame[0] <= now), None)
        else:
            with self._lock:
                last = self._last
                now = monotonic()
        if last is None:
            return AstroState(self._source, "unavailable")
        received, message = last
        return snapshot(self._source, message, now - received, self._stale_after_s)


def _subscribe(interface: str, reader: AstroReader):
    global _bound_interface
    # Keep the SDK (and all network initialization) out of the offline import path.
    try:
        from unitree_sdk2py.core.channel import ChannelFactoryInitialize, ChannelSubscriber
        from unitree_sdk2py.idl.unitree_go.msg.dds_ import SportModeState_
    except Exception as exc:
        raise RuntimeError(
            f"Live telemetry requires Unitree SDK2 Python and CycloneDDS: {exc}"
        ) from exc

    try:
        # The SDK's process-wide factory silently ignores later interface changes.
        with _factory_lock:
            if _bound_interface is None:
                ChannelFactoryInitialize(0, interface)
                _bound_interface = interface
            elif _bound_interface != interface:
                raise RuntimeError(f"DDS already uses {_bound_interface}; start a new process")
        subscriber = ChannelSubscriber(_TOPIC, SportModeState_)
        subscriber.Init(reader._receive)
    except Exception as exc:
        raise RuntimeError(f"Could not subscribe to {_TOPIC} on {interface}: {exc}") from exc
    return subscriber


@contextmanager
def open_astro(
    *, source: Source = "replay", interface: str | None = None, stale_after_s: float = 1.0
) -> Iterator[AstroReader]:
    """Open synthetic replay, or explicitly request live telemetry on one interface."""
    if source not in ("replay", "live"):
        raise ValueError("source must be 'replay' or 'live'")
    if type(stale_after_s) not in (int, float) or not 0 < stale_after_s < math.inf:
        raise ValueError("stale_after_s must be positive and finite")

    reader = AstroReader(source, stale_after_s)
    if source == "replay":
        if interface is not None:
            raise ValueError("an interface requires explicit live mode")
        yield reader
        return

    # The SDK interpolates this name into its DDS XML configuration.
    if not interface or not re.fullmatch(r"[\w.:-]+", interface, re.ASCII):
        raise ValueError("live mode requires an explicit network interface name")
    subscriber = _subscribe(interface, reader)
    try:
        yield reader
    finally:
        subscriber.Close()
