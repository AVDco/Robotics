# Astro A2-W telemetry

Develop Python features on the laptop with Astro powered off. The default
three-second replay uses **synthetic messages**, not a recording or a physics
simulation. It needs only Python 3.10+ and the standard library.

## Try it

From PowerShell, in any directory:

```powershell
wsl.exe -d Ubuntu-22.04 --cd 'C:\Robotics' --exec python3 -B -m astro_a2w
```

Or from Ubuntu 22.04 in WSL:

```bash
cd /mnt/c/Robotics
python3 -m astro_a2w
python3 -m astro_a2w --json
```

The demo shows a full message, partial readings, a gap long enough for data
to go stale, a message with no usable fields, then a fresh reading. `--json`
prints every field as one JSON object per line. `source: "replay"` always
means synthetic input in this version.

## Write a feature

Save a Python file next to the `astro_a2w/` directory in `C:\Robotics`.
For example, here's how to describe Astro's mode:

```python
from astro_a2w import AstroReader, open_astro

def describe(astro: AstroReader) -> str:
    state = astro.get_state()
    if state.freshness != "fresh":
        return f"Telemetry is {state.freshness}."
    if state.mode is None:
        return "No mode reported."
    return state.mode_name or f"Unrecognized mode {state.mode}"

with open_astro() as astro:
    print(describe(astro))  # DEFAULT_MODE from the synthetic replay
```

Open one reader for the lifetime of your feature. `get_state()` returns an
immutable snapshot immediately. Read again to refresh its age. To try other
scenarios, edit the time offsets and message fields in [samples.py](samples.py).
The last frame ages normally after the replay ends; reopening starts over.

A DimOS module or a Unitree robot skill adapter can take the same `AstroReader`
as `describe()` above. Call `get_state()` on each update and use
`dataclasses.asdict(state)` for a plain dictionary. Pass through `source`,
`freshness`, and `age_s`. Keep missing fields unknown instead of filling in the
skill's default battery, temperature, or pose. Neither framework is required.

For the installed [DimOS live monitor](../DimOS/astro/README.md), select
**5** in the Windows DimOS launcher. This runs the reader on PC2 over SSH
and keeps the DimOS and Rerun components on the laptop.

## Reading the result

| Field | Meaning |
|---|---|
| `source` | `replay` (synthetic) or `live` (DDS subscriber) |
| `freshness` | `fresh`, `stale` (last known only), or `unavailable` (no usable reading) |
| `age_s` | Seconds since local receipt or the frame's replay offset; `None` if unavailable |
| `mode`, `mode_name` | Numeric mode and A2 SDK label. Unlisted mode IDs keep their number. |
| `position`, `velocity` | Three components in SDK order. Position is odometry, not a verified distance. |
| `quaternion_wxyz`, `gyroscope` | Optional IMU orientation in SDK order and angular rates from the same packet. Missing or non-unit orientation is unknown. |
| `gait_type`, `progress`, `body_height`, `yaw_speed`, `error_code` | Raw reported values, with no inferred units, health verdict, or conversion |

`open_astro(stale_after_s=1.0)` marks a sample stale at one second by default.
Freshness measures **arrival**, not robot clock time or the validity of every
sensor. Each message replaces the previous one. Missing or invalid values are
`None` (`null` in JSON); a reported zero stays zero. This topic has no battery
level. A mode label does not establish support for a maneuver.

## Live subscriber (verified on Astro's PC2)

The live source needs `unitree_sdk2py`, CycloneDDS, and a Linux interface with
DDS connectivity to Astro. Use a fresh Python process: the SDK keeps its first
interface for the process lifetime. In WSL, the Linux interface name and DDS
reachability must be checked separately from Windows.

Both options are required. Replace `INTERFACE_NAME` with the verified Linux
interface. The CLI polls twice a second until Ctrl+C:

```bash
python3 -m astro_a2w --live --interface INTERFACE_NAME
```

In Python, change only the `with` line to
`with open_astro(source="live", interface="INTERFACE_NAME") as astro:`.
Expect `unavailable` until the first usable packet arrives. Exiting the block
closes the subscriber. There is no fallback to synthetic readings.

The subscriber uses domain 0, topic `rt/lf/sportmodestate`, and
`unitree_go.msg.dds_.SportModeState_`. It has no command publisher or motion
client. The source references are the [A2 SDK example](../unitree_sdk2_python/example/a2/sport/a2_sport_state.py),
[message definition](../unitree_sdk2_python/unitree_sdk2py/idl/unitree_go/msg/dds_/_SportModeState_.py),
and [Astro's mode observer](../Astro_dog/voice_commander/motion_observer.cpp).
Live A2-W delivery was verified on PC2 `eth0`. Laptop WSL discovery is a
separate network path; use the DimOS monitor for this laptop.

## Offline checks

From `/mnt/c/Robotics`:

```bash
python3 -B -m unittest discover -s tests -p test_astro_a2w.py -v
```

The SDK codec test serializes and deserializes a synthetic packet in memory
and skips if the SDK is absent. No test starts DDS discovery or a subscriber.
