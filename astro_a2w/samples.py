"""Synthetic inputs for offline development, never recordings from Astro.

Each entry replaces the previous message at the given offset in seconds.
The gap after 1.0 demonstrates stale data; the empty message has no usable fields.
"""

from types import SimpleNamespace as Sample

FRAMES = (
    (0.0, Sample(mode=3, progress=0.0, gait_type=0, position=[0.0, 0.0, 0.0],
                 velocity=[0.0, 0.0, 0.0], body_height=0.55, yaw_speed=0.0, error_code=0)),
    (0.5, Sample(mode=3, velocity=[0.2, 0.0, 0.0])),
    (1.0, Sample(mode=3, position=[0.1, 0.0, 0.0], velocity=[0.2, 0.0, 0.0])),
    (2.5, Sample()),
    (3.0, Sample(mode=1, position=[0.1, 0.0, 0.0], velocity=[0.0, 0.0, 0.0])),
)
