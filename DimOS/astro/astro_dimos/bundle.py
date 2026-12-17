"""Build the read-only PC2 program from this checkout using Ubuntu's SDK Python."""

from pathlib import Path
import sys


def program() -> str:
    # System Python 3.10 can resolve the same SDK imports as PC2. DimOS uses
    # its own Python 3.12, so neither environment needs the other's packages.
    here = Path(__file__).resolve().parent
    root = here.parents[2]
    sdk = root / "unitree_sdk2_python"
    sys.path.insert(0, str(sdk))
    from unitree_sdk2py.core.channel import ChannelSubscriber  # noqa: F401
    from unitree_sdk2py.idl.unitree_go.msg.dds_ import SportModeState_  # noqa: F401

    sources = {}
    for key, module in tuple(sys.modules.items()):
        if key == "unitree_sdk2py" or key.startswith("unitree_sdk2py."):
            path = Path(module.__file__).resolve()
            if not path.is_relative_to(sdk) or path.suffix != ".py":
                raise ValueError(f"Unexpected SDK source: {path}")
            sources[key] = (path.name == "__init__.py", path.read_text())
    for name in ("__init__", "reader", "samples", "state"):
        key = "astro_a2w" if name == "__init__" else f"astro_a2w.{name}"
        sources[key] = (name == "__init__", (root / "astro_a2w" / f"{name}.py").read_text())
    code = f"sources = {sources!r}\n" + LOADER + (here / "pc2.py").read_text()
    compile(code, "astro-pc2", "exec")
    return code


LOADER = """
import importlib.abc
import importlib.util
import sys

class Sources(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname, path=None, target=None):
        if fullname in sources:
            return importlib.util.spec_from_loader(fullname, self, is_package=sources[fullname][0])

    def exec_module(self, module):
        exec(compile(sources[module.__name__][1], module.__name__, 'exec'), module.__dict__)

sys.meta_path.insert(0, Sources())
from unitree_sdk2py.core import channel
channel.ChannelConfigHasInterface = channel.ChannelConfigHasInterface.replace('/tmp/cdds.LOG', '/dev/null')
"""

if __name__ == "__main__":
    sys.stdout.buffer.write(program().encode())
