"""Native Windows OpenSSH with a visible console and a binary stdout pipe to WSL."""

import ctypes
import os
from pathlib import Path
import subprocess
import sys
import threading


def main() -> int:
    size = int(sys.stdin.buffer.readline(16))
    if not 0 < size <= 1024 * 1024:
        raise ValueError("Invalid program size")
    program = sys.stdin.buffer.read(size)
    if len(program) != size:
        raise ValueError("Incomplete program")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.FreeConsole()
    if not kernel.AllocConsole():
        raise ctypes.WinError(ctypes.get_last_error())
    kernel.SetConsoleTitleW("Astro A2-W | DimOS - PC2 sign-in")
    ssh = Path(os.environ["SystemRoot"]) / "System32/OpenSSH/ssh.exe"
    args = [str(ssh), "-T", "-o", "StrictHostKeyChecking=yes", "-o", "UpdateHostKeys=no",
            "-o", "ForwardAgent=no", "-o", "ClearAllForwardings=yes", "-o", "ConnectTimeout=8",
            "-o", "ServerAliveInterval=4", "-o", "ServerAliveCountMax=2",
            "-o", "NumberOfPasswordPrompts=1", "unitree@192.168.124.162",
            "exec python3 -B -"]
    with open("CONOUT$", "w", buffering=1) as console:
        print("Astro A2-W  |  DimOS sensor monitor  |  READ ONLY\n"
              "Enter the PC2 password at the SSH prompt. Typing is hidden.\n"
              "Keep this window open while viewing. Close it to disconnect.\n", file=console)
        # No shell text conversion, password handling or SSH credential caching.
        with subprocess.Popen(args, stdin=subprocess.PIPE, stdout=sys.stdout.buffer,
                              stderr=console) as proc:
            def on_disconnect() -> None:
                # Raw read avoids holding Python's buffered stdin lock at exit.
                os.read(0, 1)
                if proc.poll() is None:
                    proc.terminate()

            threading.Thread(target=on_disconnect, daemon=True).start()
            try:
                proc.stdin.write(program)
                proc.stdin.close()
            except BrokenPipeError:
                pass
            return proc.wait()


if __name__ == "__main__":
    sys.exit(main())
