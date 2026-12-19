#!/usr/bin/env bash
# Sets up everything on Arch / CachyOS: habit tracker, Jarvis (in Docker), the personal greeter,
# and the link to your finance planner (Surplus).
#
#   bash -c "$(curl -fsSL https://raw.githubusercontent.com/devyaegis/project-jarvis/main/setup.sh)"
#
# Safe to run again: it updates the repos and re-runs the installers.
# Options:
#   STORAGE=/media/you/Drive  put the code, the AI model and Docker's images on another drive
#                             (remembered for later runs)
#   PROJECTS_DIR=~/code       where repos go (default ~/Projects, or $STORAGE/Projects)
#   FINANCE_DIR=~/somewhere   your existing finance-planner, if it's not in ~/finance-planner or ~/Projects
#   SKIP_GREETER=1  SKIP_FINANCE=1
set -e
SAVED_STORAGE="$HOME/.config/jarvis/storage"
[ -z "${STORAGE:-}" ] && [ -f "$SAVED_STORAGE" ] && STORAGE="$(cat "$SAVED_STORAGE")"
if [ -n "${STORAGE:-}" ]; then
  export STORAGE="${STORAGE%/}"
  [ -d "$STORAGE" ] || { echo "STORAGE=$STORAGE doesn't exist. Is the drive mounted?"; exit 1; }
  export PROJECTS_DIR="${PROJECTS_DIR:-$STORAGE/Projects}"
else
  export PROJECTS_DIR="${PROJECTS_DIR:-$HOME/Projects}"
fi
step() { printf '\n\033[1;35m######## %s ########\033[0m\n' "$1"; }
warn() { printf '\033[1;33m!\033[0m %s\n' "$1"; }

command -v git >/dev/null 2>&1 || sudo pacman -S --needed --noconfirm git
mkdir -p "$PROJECTS_DIR" 2>/dev/null || { sudo mkdir -p "$PROJECTS_DIR" && sudo chown "$(id -u):$(id -g)" "$PROJECTS_DIR"; }

# Update a repo in place, or download it. A copy with your own unsaved changes is left alone.
get() {
  local name="$1" dir="$2"
  if [ -d "$dir/.git" ]; then
    if ! git -C "$dir" pull --ff-only; then
      warn "$name in $dir has local changes or a different history, so it was NOT updated."
      warn "Your copy is untouched. To update it yourself: cd $dir && git status"
    fi
  else
    git clone "https://github.com/devyaegis/$name.git" "$dir"
  fi
}

step "Getting the code into $PROJECTS_DIR"
get habit-tracker "$PROJECTS_DIR/habit-tracker"
get project-jarvis "$PROJECTS_DIR/project-jarvis"
# The greeter repo was renamed from custom-greeter; an existing copy under the old name is kept and updated
GREETER_DIR="$PROJECTS_DIR/personal-greeter"
[ ! -d "$GREETER_DIR/.git" ] && [ -d "$PROJECTS_DIR/custom-greeter/.git" ] && GREETER_DIR="$PROJECTS_DIR/custom-greeter"
[ -z "${SKIP_GREETER:-}" ] && get personal-greeter "$GREETER_DIR"

# Your finance planner: use the copy you already have (its guide installs it to ~/finance-planner)
if [ -z "${SKIP_FINANCE:-}" ]; then
  if [ -z "${FINANCE_DIR:-}" ]; then
    for d in "$HOME/finance-planner" "$PROJECTS_DIR/finance-planner"; do
      [ -d "$d/.git" ] && { FINANCE_DIR="$d"; break; }
    done
  fi
  export FINANCE_DIR="${FINANCE_DIR:-$PROJECTS_DIR/finance-planner}"
  if [ -d "$FINANCE_DIR/.git" ]; then
    step "Updating your finance planner in $FINANCE_DIR (your data in ~/SurplusData is not touched)"
  else
    step "Getting the finance planner into $FINANCE_DIR"
  fi
  get finance-planner "$FINANCE_DIR"
  # If Surplus already runs as a service here, apply the update the way its own guide does
  if systemctl --user cat surplus.service >/dev/null 2>&1 && [ -f "$FINANCE_DIR/bot/.env" ]; then
    (cd "$FINANCE_DIR/bot" && ./install-linux.sh) || warn "Surplus' installer had a problem; see the messages above."
  fi
fi

step "1/3 Habit tracker"
(cd "$PROJECTS_DIR/habit-tracker" && ./install.sh)

step "2/3 Jarvis"
(cd "$PROJECTS_DIR/project-jarvis" && ./install.sh)

if [ -z "${SKIP_GREETER:-}" ]; then
  step "3/3 Greeter (installed, not switched on yet)"
  (cd "$GREETER_DIR" && ./install.sh)
fi

"$HOME/.local/bin/planner" project scan "$PROJECTS_DIR" >/dev/null 2>&1 || true

step "All set"
cat <<EOF
1. Log out and back in once (first install only), then type:  ai
2. Add the tiles: right-click the desktop > Add Widgets > Habit Tracker / Jarvis
3. Greeter: try it, then switch it on:
     cd $GREETER_DIR && ./preview.sh lock && ./preview.sh login && ./enable.sh
EOF
if [ -z "${SKIP_FINANCE:-}" ] && ! systemctl --user cat surplus.service >/dev/null 2>&1; then
  echo "4. Surplus isn't running as a service yet. Jarvis can read your finances, but to log"
  echo "   spending start it once: see $FINANCE_DIR/docs/LINUX.md"
fi
