#!/bin/bash
# Entry point for the Desktop and Robotics shortcuts.
here=/mnt/c/Robotics/DimOS/launch
if ! source "$here/environment.sh"; then
    read -rp "Press Enter to close. "
    exit 1
fi

run() {
    case "$1" in
        replay|1) bash "$here/replay.sh" ;;
        terminal|2) bash --noprofile --rcfile "$here/terminal.sh" -i ;;
        check|3) python -IBu "$here/check.py" && uv pip check --python "$VIRTUAL_ENV/bin/python" ;;
        folder|4) explorer.exe 'C:\Robotics\00 - Start Here\software\DimOS' >/dev/null 2>&1 || : ;;
        astro|5) bash "$DIMOS_WINDOWS/astro/run.sh" ;;
        map|6) bash "$DIMOS_WINDOWS/astro/run.sh" --map ;;
        *) echo "Choose 1, 2, 3, 4, 5, 6 or Q." ;;
    esac
}

if [[ ${1:-} == replay && -t 0 ]]; then
    printf '\033]0;DimOS | Go2 replay\007'
    run replay || read -rp "Press Enter to return to DimOS. "
elif [[ -n ${1:-} ]]; then
    run "$1"
    status=$?
    if [[ -t 0 && $1 != terminal ]]; then read -rp "Press Enter to close. "; fi
    exit "$status"
fi

while true; do
    if [[ -t 1 ]]; then printf '\033]0;DimOS | Robotics\007\033[2J\033[H'; fi
    printf '\n  DimOS   /   Robotics                                        Ubuntu 22.04\n'
    printf '  -----------------------------------------------------------------------\n\n'
    printf '  1   Watch Go2 replay       Recorded camera, LiDAR and map  |  60 sec\n'
    printf '  2   Open DimOS terminal    Python 3.12 and the DimOS command line\n'
    printf '  3   Check installation     GPU, simulation, data and Astro sample\n'
    printf '  4   Open DimOS folder      Shortcuts and setup guide\n'
    printf '  5   Astro A2-W live        Read-only sensors and Windows Rerun viewer\n'
    printf '  6   Astro A2-W mapping     Live SLAM floor map, path and dual LiDAR\n\n'
    printf '  Q   Quit\n\n'
    read -rp '  Choose an option: ' choice || break
    [[ $choice != [Qq] ]] || break
    run "$choice"
    if [[ $choice != 2 && $choice != 4 ]]; then
        read -rp "Press Enter to return to DimOS. " || break
    fi
done
