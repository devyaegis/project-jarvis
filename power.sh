#!/usr/bin/env bash
# ai-power: turn the AI on and off. You use it through these commands:
#   ai on | off | toggle | status       everything: the model, Jarvis, Elmer and Gisa (off frees the GPU for games)
#   jarvis on | off | status            Jarvis' chat only; Elmer, Gisa and the reminders keep running
#   elmer on | off | status             Elmer only
# Add --notify for a desktop message. Off stays off after a reboot until you turn it on.
#
# Under the hood: ai-power all <action> [--notify] · ai-power persona <name> <action> [--notify]
REPO='@REPO@'
OFF_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/assistant/off"
SERVICES=(jarvis ollama)   # the proxy stays up, so reminders and Google sync keep working

NOTIFY=0; ARGS=()
for a in "$@"; do [ "$a" = "--notify" ] && NOTIFY=1 || ARGS+=("$a"); done
set -- "${ARGS[@]}"

say() {
  echo "$1"
  [ "$NOTIFY" = 1 ] && command -v notify-send >/dev/null && notify-send -a Jarvis -i internet-chat "AI" "$1"
  return 0
}
model_on() { [ "$(docker inspect -f '{{.State.Running}}' jarvis-ollama 2>/dev/null)" = "true" ]; }
title() { echo "${1^}"; }
personas() { echo jarvis; ls "${XDG_CONFIG_HOME:-$HOME/.config}/assistant/personas" 2>/dev/null; }
need_docker() {
  docker info >/dev/null 2>&1 && return 0
  say "Can't reach Docker. If you just installed Jarvis, log out and back in once."; exit 1
}
gisa_jobs() { systemctl --user list-units --plain --no-legend 'gisa-*.service' 2>/dev/null | awk '{print $1}'; }

all_on() {
  need_docker
  (cd "$REPO" && docker compose up -d >/dev/null 2>&1) || { say "Couldn't start the AI. Run: cd '$REPO' && docker compose up -d"; exit 1; }
}

all() {
  local action="${1:-status}"
  if [ "$action" = toggle ]; then model_on && action=off || action=on; fi
  case "$action" in
    off)
      need_docker
      local jobs; jobs="$(gisa_jobs)"
      # shellcheck disable=SC2086
      [ -n "$jobs" ] && systemctl --user stop $jobs && echo "Stopped Gisa analyses: $(echo $jobs)"
      (cd "$REPO" && docker compose stop "${SERVICES[@]}" >/dev/null 2>&1) || { say "Couldn't turn the AI off. Run: ai off"; exit 1; }
      say "All AI is off (Jarvis, Elmer, Gisa and the model). The GPU is free. Turn it back on with: ai on" ;;
    on)
      all_on
      local off; off="$(ls "$OFF_DIR" 2>/dev/null | tr '\n' ' ')"
      say "The AI is on.${off:+ Still switched off on their own: $off(turn on with: <name> on)}" ;;
    status) status ;;
    *) sed -n '2,6p' "$0" | sed 's/^# *//'; exit 1 ;;
  esac
}

persona() {
  local name="${1,,}" action="${2:-status}"
  if ! personas | grep -qx "$name"; then echo "No persona '$name'. Personas: $(personas | tr '\n' ' ')"; exit 1; fi
  if [ "$action" = toggle ]; then [ -e "$OFF_DIR/$name" ] && action=on || action=off; fi
  case "$action" in
    off)
      mkdir -p "$OFF_DIR" && touch "$OFF_DIR/$name"
      say "$(title "$name") is off. The rest keeps running. Turn it back on with: $name on (everything off: ai off)" ;;
    on)
      rm -f "$OFF_DIR/$name"
      if model_on; then say "$(title "$name") is on."
      else all_on && say "$(title "$name") is on (the model was off, so it's started too)."; fi ;;
    status)
      if [ -e "$OFF_DIR/$name" ]; then echo "$(title "$name") is off."
      elif model_on; then echo "$(title "$name") is on."
      else echo "$(title "$name") is on, but all AI is off (ai on)."; fi ;;
    *) sed -n '2,6p' "$0" | sed 's/^# *//'; exit 1 ;;
  esac
}

status() {
  if model_on; then echo "AI: on"; else echo "AI: off (everything; turn on with: ai on)"; fi
  for p in $(personas); do
    if [ -e "$OFF_DIR/$p" ]; then echo "  $(title "$p"): off"; else echo "  $(title "$p"): on"; fi
  done
  gisa_jobs | sed 's/^/  Gisa analysis running: /'
  command -v nvidia-smi >/dev/null && nvidia-smi --query-gpu=memory.used,memory.total --format=csv,noheader | sed 's/^/GPU memory used: /'
  return 0
}

case "$1" in
  all) shift; all "$@" ;;
  persona) shift; persona "$@" ;;
  *) sed -n '2,6p' "$0" | sed 's/^# *//'; exit 1 ;;
esac
