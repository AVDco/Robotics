"""Normalize the subset of SportModeState_ used by Astro, without importing DDS."""

from dataclasses import dataclass
from typing import Literal

Source = Literal["replay", "live"]
Vector = tuple[float, float, float]
_FLOAT32_MAX = 3.4028234663852886e38  # SportModeState_ scalar/vector element type

# unitree_sdk2_python/example/a2/sport/a2_sport_state.py and Astro's
# voice_commander/motion_observer.cpp use the same numeric mode table.
_MODES = (
    "PASSIVE", "STAND_DOWN", "STAND_UP", "DEFAULT_MODE", "RUNNING_MODE",
    "CLIMB_MODE", "LEFT_SIDE_GAIT", "RIGHT_SIDE_GAIT", "HANDSTAND",
    "BIPED_STAND", "FRONT_FLIP", "BACK_FLIP", "RECOVERY", "BASE_HEIGHT_CTRL",
)


@dataclass(frozen=True)
class AstroState:
    """One snapshot. Stale values describe the last reading, not current state."""

    source: Source
    freshness: Literal["fresh", "stale", "unavailable"]
    age_s: float | None = None
    mode: int | None = None
    mode_name: str | None = None
    progress: float | None = None
    gait_type: int | None = None
    position: Vector | None = None
    velocity: Vector | None = None
    body_height: float | None = None
    yaw_speed: float | None = None
    error_code: int | None = None
    quaternion_wxyz: tuple[float, float, float, float] | None = None
    gyroscope: Vector | None = None


def _uint(value: object, maximum: int) -> int | None:
    return value if type(value) is int and 0 <= value <= maximum else None


def _number(value: object) -> float | None:
    # Explicitly exclude booleans; the range check also rejects NaN and infinity.
    if type(value) in (float, int) and abs(value) <= _FLOAT32_MAX:
        return float(value)
    return None


def _vector(value: object) -> Vector | None:
    if not isinstance(value, (tuple, list)) or len(value) != 3:
        return None
    x, y, z = map(_number, value)
    if x is None or y is None or z is None:
        return None
    return x, y, z


def _orientation(value: object) -> tuple[float, float, float, float] | None:
    if not isinstance(value, (tuple, list)) or len(value) != 4:
        return None
    w, x, y, z = map(_number, value)
    if w is None or x is None or y is None or z is None:
        return None
    if not 0.98 <= w*w + x*x + y*y + z*z <= 1.02:
        return None
    return w, x, y, z


def snapshot(source: Source, message: object, age_s: float, stale_after_s: float) -> AstroState:
    """Decode a single SDK-shaped message. Never merge fields across readings."""
    mode = _uint(getattr(message, "mode", None), 255)
    progress = _number(getattr(message, "progress", None))
    gait_type = _uint(getattr(message, "gait_type", None), 255)
    position = _vector(getattr(message, "position", None))
    velocity = _vector(getattr(message, "velocity", None))
    body_height = _number(getattr(message, "body_height", None))
    yaw_speed = _number(getattr(message, "yaw_speed", None))
    error_code = _uint(getattr(message, "error_code", None), 0xFFFFFFFF)
    imu = getattr(message, "imu_state", None)
    quaternion = _orientation(getattr(imu, "quaternion", None))
    gyro = _vector(getattr(imu, "gyroscope", None))
    fields = (mode, progress, gait_type, position, velocity, body_height, yaw_speed, error_code,
              quaternion, gyro)
    if all(field is None for field in fields):
        return AstroState(source, "unavailable")

    return AstroState(
        source=source,
        freshness="stale" if age_s >= stale_after_s else "fresh",
        age_s=age_s,
        mode=mode,
        mode_name=_MODES[mode] if mode is not None and mode < len(_MODES) else None,
        progress=progress,
        gait_type=gait_type,
        position=position,
        velocity=velocity,
        body_height=body_height,
        yaw_speed=yaw_speed,
        error_code=error_code,
        quaternion_wxyz=quaternion,
        gyroscope=gyro,
    )
