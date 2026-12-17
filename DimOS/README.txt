DimOS 0.0.16.post1  |  Robotics

Double-click DimOS on the Windows desktop. Type a number and press Enter.

  1   Watch Go2 replay. A 60-second recording opens in Rerun Viewer.
      It takes a few seconds for the camera, charts and 3D map to appear.
      At the end, the stream disconnects. Use the timeline to review it,
      or close the viewer and choose 1 again to run a fresh replay.
  2   Open a Python 3.12 terminal with DimOS ready to use.
  3   Check the GPU, simulation, recording and synthetic Astro sample.
  4   Open Robotics > software > DimOS. The same options are available
      there as direct shortcuts, alongside this guide and the project files.
  5   Astro A2-W live. Connect Ethernet to Astro and enter the PC2 password
      in the sign-in window. Leave it open. Close Rerun to stop the monitor.
  6   Astro A2-W mapping. Opens the live garage map, position, trail and
      dual LiDAR view. Wait for LIVE. Close Rerun to finish this capture.
      Each session saves its maps and path under C:\Robotics\DimOS\maps.
  Q   Close the launcher.

Terminal commands
  go2-demo              Run the offline Go2 demo with the Windows viewer.
  go2-demo headless     Run the same recording with console logs only.
  astro-live            Open the live read-only Astro dashboard.
  astro-map             Show the SLAM floor map and save a new local session.
  astro-live --headless --seconds 15    Sample Astro for 15 seconds without a viewer.
  dimos-check           Run offline checks and check package versions.
  dimos list            List the built-in blueprints.
  dimos --help          Show CLI commands and options.
  exit                  Leave the DimOS terminal.

Options 1 and 3 use the go2_short recording and synthetic Astro test data.
Option 5 uses the live astro-dimos.unitree-a2w module. See astro\README.md.
Option 6 uses astro-dimos.unitree-a2w-map and a separate viewer on port 19880.

Where things live
  C:\Robotics\DimOS\launch     Local scripts, icon and Windows Rerun viewer
  C:\Robotics\DimOS\astro      External DimOS module and live viewer
  C:\Robotics\DimOS\maps       Local floor maps and paths, by start time
  C:\Robotics\DimOS\source     Official Git checkout pinned to v0.0.16.post1
  Ubuntu-22.04: ~/Robotics/DimOS
    .venv                      Installed DimOS package and dependencies
    python, tools              CPython 3.12.16 and uv
    data/go2_short.db          Local camera, LiDAR and odometry recording
    requirements.lock          Installed package versions
    logs                       Replay, viewer and setup logs
    config, state, cache       Local settings and generated data

The Windows checkout is for inspecting source. The launcher runs the
released wheel in WSL. For a regular Ubuntu-22.04 shell, run:
  bash /mnt/c/Robotics/DimOS/launch/start.sh

Setup notes
  Installed dimos[base,unitree,sim,cuda]==0.0.16.post1 with uv, CUDA 12.8
  wheels and PyTorch 2.11.0+cu128. ONNX Runtime and its GPU package use
  1.25.1 for CUDA 12. OpenCV and its contrib package use 4.14.0.94.
  When rebuilding, install the GPU and contrib wheels last because they
  share files with the base packages.

  The native Windows Rerun 0.32.0 viewer comes from the matching official
  rerun-sdk wheel. It avoids WSLg rendering issues. The replay uses local
  ports 19877 and 19878; run one replay at a time. If the viewer fails,
  use go2-demo headless and check logs/replay-viewer.log.

Verified here: full Go2 mapping replay with Windows viewer, PyTorch and
ONNX CUDA computation on the RTX 5060 Laptop GPU, a MuJoCo physics step,
DimOS JPEG encoding and an offline Astro sample round trip.

Documentation: https://docs.dimensional.org/
Release: https://github.com/dimensionalOS/dimos/releases/tag/v0.0.16.post1
