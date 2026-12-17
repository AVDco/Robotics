# Interactive shell for DimOS only. No changes to the user's ~/.bashrc.
source /mnt/c/Robotics/DimOS/launch/environment.sh || exit 1
export REPLAY=true REPLAY_DB="$DIMOS_LOCAL/data/go2_short.db" VIEWER=none
go2-demo()    { bash "$DIMOS_WINDOWS/launch/replay.sh" "$@"; }
astro-live()  { bash "$DIMOS_WINDOWS/astro/run.sh" "$@"; }
astro-map()   { bash "$DIMOS_WINDOWS/astro/run.sh" --map "$@"; }
dimos-check() { bash "$DIMOS_WINDOWS/launch/start.sh" check </dev/null; }
PS1='(DimOS) \w \$ '
printf '\n  DimOS  |  %s  |  Ubuntu 22.04\n\n' "$(python -V)"
printf '  go2-demo            Watch the offline Go2 replay in Windows\n'
printf '  go2-demo headless   Run the replay without the viewer\n'
printf '  astro-live          Watch Astro A2-W sensors in Windows (read only)\n'
printf '  astro-map           Watch and save Astro’s live floor map and path\n'
printf '  dimos-check         Verify this installation\n'
printf '  dimos list          List blueprints\n'
printf '  dimos --help        Show CLI commands\n'
printf '  exit                Leave the DimOS shell\n\n'
