"""Local DimOS health check: no robot, DDS connection, model download or API key."""
from importlib.metadata import version
from pathlib import Path
import sqlite3
import sys

import numpy as np
from dimos.msgs.geometry_msgs.Vector3 import Vector3
from dimos.msgs.sensor_msgs.Image import Image


def check(condition, label):
    if not condition:
        raise RuntimeError(f"Check failed: {label}")
    print(f"  OK  {label}")


print(f"\nDimOS {version('dimos')}  |  Python {sys.version.split()[0]}\n")
image = Image.from_numpy(np.zeros((16, 16, 3), dtype=np.uint8))
check(image.to_jpeg_bytes().startswith(b"\xff\xd8"), "DimOS image -> JPEG")

db = Path("data/go2_short.db").resolve()
with sqlite3.connect(db.as_uri() + "?mode=ro&immutable=1", uri=True) as recording:
    for stream in ("color_image", "lidar", "odom"):
        count, duration = recording.execute(
            f"SELECT count(*), max(ts) - min(ts) FROM {stream}"
        ).fetchone()
        check(count and duration > 0, f"Go2 {stream}: {count} samples in {duration:.1f}s")

sys.path.append("/mnt/c/Robotics")
from astro_a2w import open_astro

with open_astro(source="replay") as reader:
    sample = reader.get_state()
    check(sample.source == "replay" and sample.freshness == "fresh" and sample.position is not None,
          "Astro A2-W synthetic input")
    point = Vector3(sample.position)
    check(Vector3(point.lcm_decode(point.lcm_encode())).as_tuple == sample.position,
          "Astro sample -> DimOS Vector3 -> local LCM round trip")

import mujoco

model = mujoco.MjModel.from_xml_string(
    '<mujoco><worldbody><body><freejoint/><geom type="sphere" size=".1"/></body></worldbody></mujoco>'
)
data = mujoco.MjData(model)
mujoco.mj_step(model, data)
check(data.time > 0 and data.qvel[2] < 0, f"MuJoCo {mujoco.__version__} physics step")

import onnx
from onnx import helper
import onnxruntime as ort

def matrix(name):
    return helper.make_tensor_value_info(name, onnx.TensorProto.FLOAT, [8, 8])


graph = helper.make_graph([helper.make_node("MatMul", ["x", "x"], ["y"])],
                          "offline", [matrix("x")], [matrix("y")])
model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 18)], ir_version=9)
settings = ort.SessionOptions()
settings.add_session_config_entry("session.disable_cpu_ep_fallback", "1")
session = ort.InferenceSession(model.SerializeToString(), sess_options=settings,
                               providers=["CUDAExecutionProvider"])
x = np.ones((8, 8), dtype=np.float32)
result = session.run(None, {"x": x})[0]
check(session.get_providers()[0] == "CUDAExecutionProvider" and np.all(result == 8),
      f"ONNX Runtime {ort.__version__} CUDA matrix multiply")

import torch

check((torch.ones(1, device="cuda") + 1).item() == 2,
      f"PyTorch {torch.__version__} on {torch.cuda.get_device_name(0)}")
print("\nOffline checks passed.\n")
