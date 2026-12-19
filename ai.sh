#!/usr/bin/env bash
# ai: talk to Jarvis (ai @elmer … for Elmer). ai on | off | toggle | status turns all the AI on or off.
case "$1" in
  on|off|toggle|status)
    if [ $# -eq 1 ] || { [ $# -eq 2 ] && [ "$2" = --notify ]; }; then exec "$HOME/.local/bin/ai-power" all "$@"; fi ;;
esac
persona=jarvis; next="$1"
case "$1" in @?*) persona="${1#@}"; persona="${persona,,}"; next="$2" ;; esac
# a persona switched off doesn't chat; --check, --tools … still work
if [ -e "${XDG_DATA_HOME:-$HOME/.local/share}/assistant/off/$persona" ] && [[ "$next" != --* ]]; then
  echo "${persona^} is off. Turn it on with: $persona on"; exit 1
fi
if ! docker info >/dev/null 2>&1; then
  echo "Can't reach Docker. If you just installed Jarvis, log out and back in once."; exit 1
fi
if [ "$(docker inspect -f '{{.State.Running}}' jarvis-assistant 2>/dev/null)" != "true" ]; then
  echo "All AI is off. Turn it on with: ai on"; exit 1
fi
flags=(-i); [ -t 0 ] && [ -t 1 ] && flags+=(-t)
exec docker exec "${flags[@]}" jarvis-assistant ai "$@"
