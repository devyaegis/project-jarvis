#!/usr/bin/env bash
# One-shot setup for Jarvis on Arch / CachyOS, running in Docker. Safe to re-run to update.
#   ./install.sh                         default model; projects next to this repo
#   MODEL=qwen3:8b ./install.sh          use a different model
#   PROJECTS_DIR=~/code ./install.sh     where your project folders live (default: the folder this repo is in;
#                                        Jarvis gets read-only access)
#   STORAGE=/media/you/Drive ./install.sh   put the big files (model, Docker images) on another drive;
#                                           remembered for later runs
set -e
cd "$(dirname "$0")"
REPO="$PWD"

[ -n "${MODEL:-}" ] && MODEL_SET_BY_USER=1
MODEL="${MODEL:-qwen3.5:9b}"
OLD_DEFAULT_MODELS="qwen3.5:4b"   # earlier defaults: moved to MODEL on the next run, then removed
FALLBACK_MODEL="qwen3:4b"
# setup.sh puts every repo side by side, so the projects folder is the one this repo is in
# (running ./install.sh by hand then finds the same finance-planner as setup.sh)
PROJECTS_DIR="${PROJECTS_DIR:-$(dirname "$REPO")}"
CONFIG="$HOME/.config/assistant/config.json"
step() { printf '\n\033[1;32m==>\033[0m %s\n' "$1"; }

# 0. Needs the habit tracker first (its `habit` command goes into the container too)
if [ ! -f "$HOME/.local/bin/habit" ]; then
  echo "Install the habit tracker first: https://github.com/devyaegis/habit-tracker (./install.sh there)"
  exit 1
fi

# 0b. Where the big files go. STORAGE=/media/you/Drive moves the model and (if the drive's
#     format allows) Docker's images there. The choice is remembered for later runs.
SAVED_STORAGE="$HOME/.config/jarvis/storage"
[ -z "${STORAGE:-}" ] && [ -f "$SAVED_STORAGE" ] && STORAGE="$(cat "$SAVED_STORAGE")"
MODELS_DIR=""
if [ -n "${STORAGE:-}" ]; then
  STORAGE="${STORAGE%/}"
  if [ ! -d "$STORAGE" ]; then
    echo "STORAGE=$STORAGE doesn't exist. Is the drive plugged in and mounted?"; exit 1
  fi
  ST_MOUNT="$(findmnt -no TARGET --target "$STORAGE")"
  ST_FS="$(findmnt -no FSTYPE --target "$STORAGE")"
  ST_SRC="$(findmnt -no SOURCE --target "$STORAGE")"
  # Docker starts at boot, before you log in: a drive that only mounts at login would make
  # Docker quietly write to the empty folder underneath it, on the system drive.
  if [ "$ST_MOUNT" != "/" ] && ! findmnt --fstab -n "$ST_MOUNT" >/dev/null 2>&1; then
    UUID="$(lsblk -no UUID "$ST_SRC" 2>/dev/null | head -1)"
    OPTS="defaults,nofail"
    case "$ST_FS" in ntfs*|exfat|vfat) OPTS="defaults,nofail,uid=$(id -u),gid=$(id -g)"; [ "$ST_FS" = ntfs ] && ST_FS=ntfs3 ;; esac
    cat <<EOF

$ST_MOUNT is only mounted after you log in, so Docker can't use it at boot.
Make it mount at boot first (one line), then run this again:

  echo 'UUID=${UUID:-<the drive's UUID from: lsblk -f>} $ST_MOUNT $ST_FS $OPTS 0 2' | sudo tee -a /etc/fstab && sudo systemctl daemon-reload && sudo mount -a

(Or in KDE Partition Manager: right-click the partition > Edit Mount Point > mount at boot.)
EOF
    exit 1
  fi
  mkdir -p "$HOME/.config/jarvis"; echo "$STORAGE" > "$SAVED_STORAGE"
  sudo mkdir -p "$STORAGE/jarvis/ollama"
  sudo chown "$(id -u):$(id -g)" "$STORAGE/jarvis"
  MODELS_DIR="$STORAGE/jarvis/ollama"
  echo "Big files go to $STORAGE ($ST_FS)"
fi

# 1. Packages: Docker, NVIDIA container support, small helpers
step "Installing Docker and helpers"
gpus="$(lspci 2>/dev/null | grep -iE 'vga|3d' || true)"
pkgs=(docker docker-compose docker-buildx libnotify pacman-contrib lm_sensors git kdialog)
pkgs+=(pyside6 qt6-webengine)   # the Jarvis desktop app's own window (jarvis-app)
HAS_NVIDIA=""
if grep -qi nvidia <<<"$gpus"; then pkgs+=(nvidia-container-toolkit); HAS_NVIDIA=1; fi
FINANCE_DIR="${FINANCE_DIR:-$PROJECTS_DIR/finance-planner}"
if [ -f "$FINANCE_DIR/bot/lib/engine.js" ]; then pkgs+=(nodejs); else FINANCE_DIR=""; fi
sudo pacman -S --needed --noconfirm "${pkgs[@]}"
sudo systemctl enable --now docker
if [ -n "$HAS_NVIDIA" ] && ! grep -q nvidia /etc/docker/daemon.json 2>/dev/null; then
  sudo nvidia-ctk runtime configure --runtime=docker
  sudo systemctl restart docker
fi
if ! id -nG "$USER" | grep -qw docker; then
  sudo usermod -aG docker "$USER"
  NEED_RELOGIN=1
fi
DOCKER="docker"
docker info >/dev/null 2>&1 || DOCKER="sudo docker"

# Docker's images and containers on the storage drive too (needs a Linux filesystem)
if [ -n "${STORAGE:-}" ]; then
  case "$ST_FS" in
    ext4|btrfs|xfs|f2fs)
      NEW_ROOT="$STORAGE/docker"
      CUR_ROOT="$($DOCKER info -f '{{.DockerRootDir}}')"
      if [ "$CUR_ROOT" != "$NEW_ROOT" ]; then
        step "Moving Docker's storage to $NEW_ROOT"
        sudo systemctl stop docker docker.socket
        sudo mkdir -p "$NEW_ROOT"
        [ -d "$CUR_ROOT" ] && sudo cp -a "$CUR_ROOT/." "$NEW_ROOT/"
        sudo python3 - "$NEW_ROOT" <<'EOF'
import json, os, sys
p = "/etc/docker/daemon.json"
cfg = json.load(open(p)) if os.path.exists(p) and os.path.getsize(p) else {}
cfg["data-root"] = sys.argv[1]
os.makedirs("/etc/docker", exist_ok=True)
json.dump(cfg, open(p, "w"), indent=2)
EOF
        sudo systemctl start docker
        echo "Moved. Once Jarvis works, free the old copy with:  sudo rm -rf $CUR_ROOT"
      fi
      ;;
    *)
      echo "Docker's images stay on the system drive: $STORAGE is $ST_FS, and Docker needs ext4, btrfs or xfs."
      echo "The model (the biggest part) still goes to $STORAGE."
      ;;
  esac
fi

# The model now runs in Docker; stop a host Ollama from an earlier install so they don't fight over the GPU
if systemctl is-enabled ollama >/dev/null 2>&1; then
  echo "Turning off the host Ollama service (Jarvis' model runs in Docker now)"
  sudo systemctl disable --now ollama || true
fi

# 2. Commands that stay on the PC: reminders, greeter/widget data, system checks, the bridge
step "Installing the PC-side parts"
mkdir -p "$HOME/.local/bin" "$HOME/.config/assistant/tools" "$HOME/.local/share/assistant" \
         "$HOME/.local/share/jarvis" "$HOME/.local/share/habit-tracker" "$PROJECTS_DIR"
install -m 755 planner.py  "$HOME/.local/bin/planner"
install -m 755 syscheck.py "$HOME/.local/bin/syscheck"
install -m 755 bridge.py   "$HOME/.local/bin/jarvis-bridge"
install -m 755 gisa_job.py "$HOME/.local/bin/gisa-job"
install -m 755 jarvis_data.py "$HOME/.local/bin/jarvis-data"
install -m 755 ai_files.py "$HOME/.local/bin/ai-files"
install -m 755 ai_web.py "$HOME/.local/bin/ai-web"
cp tools/*.json "$HOME/.config/assistant/tools/"
# Rules files are yours to edit. A copy you haven't changed (it matches a version this repo shipped)
# gets the new rules; one you've edited is kept.
update_rules() {   # $1 = file in this repo, $2 = installed copy
  if [ ! -f "$2" ]; then cp "$1" "$2"; return; fi
  cmp -s "$1" "$2" && return
  local c
  for c in $(git log --format=%H -- "$1" 2>/dev/null); do
    if git show "$c:$1" 2>/dev/null | cmp -s - "$2"; then
      cp "$1" "$2"; echo "Rules: updated $2"; return
    fi
  done
  echo "Rules: kept your edited $2 (the new version is $REPO/$1)"
}
update_rules instructions.md "$HOME/.config/assistant/instructions.md"
# Personas (ai @elmer): persona.json is always updated
for p in personas/*/; do
  name="$(basename "$p")"; dest="$HOME/.config/assistant/personas/$name"
  mkdir -p "$dest"
  cp "personas/$name/persona.json" "$dest/"
  update_rules "personas/$name/instructions.md" "$dest/instructions.md"
  # `elmer on|off|status` switch only Elmer; anything else is a message to Elmer
  printf '#!/usr/bin/env bash\n[ $# -eq 1 ] && case "$1" in on|off|toggle|status) exec "$HOME/.local/bin/ai-power" persona %s "$1" ;; esac\nexec "$HOME/.local/bin/ai" @%s "$@"\n' \
    "$name" "$name" > "$HOME/.local/bin/$name"
  chmod 755 "$HOME/.local/bin/$name"
done
echo "Personas: $(ls personas | tr '\n' ' ')(type e.g. 'elmer', or 'ai @elmer …')"

# Link to Gisa (the research AI), if it's on this PC: in the Adobo suite or on its own
# Where to look for Gisa and your notes: the projects folder, your home and the storage drive
SEARCH_ROOTS=("$PROJECTS_DIR" "$HOME")
[ -n "${STORAGE:-}" ] && SEARCH_ROOTS+=("$STORAGE")
if [ -z "$GISA_DIR" ]; then
  echo "Looking for Gisa (the Adobo suite or the Gisa repo) in ${SEARCH_ROOTS[*]} …"
  GISA_DIR="$(python3 find_research.py gisa "${SEARCH_ROOTS[@]}")"
fi
GISA_PY=""
if [ -n "$GISA_DIR" ] && [ -f "$GISA_DIR/gisa.py" ]; then
  for py in "$(dirname "$GISA_DIR")/.venv/bin/python" "$GISA_DIR/.venv/bin/python"; do
    [ -x "$py" ] && "$py" -c 'import pymupdf' 2>/dev/null && { GISA_PY="$py"; break; }
  done
  if [ -z "$GISA_PY" ]; then
    echo "Gisa: setting up its Python environment in $GISA_DIR/.venv"
    python3 -m venv "$GISA_DIR/.venv" && "$GISA_DIR/.venv/bin/pip" install -q -r "$GISA_DIR/requirements.txt" \
      && GISA_PY="$GISA_DIR/.venv/bin/python"
  fi
fi
if [ -n "$GISA_PY" ]; then
  printf '#!/usr/bin/env bash\n# Gisa, the research AI (%s)\nexec "%s" "%s/gisa.py" "$@"\n' "$GISA_DIR" "$GISA_PY" "$GISA_DIR" \
    > "$HOME/.local/bin/gisa"
  chmod 755 "$HOME/.local/bin/gisa"
  echo "Research: linked to Gisa in $GISA_DIR"
else
  rm -f "$HOME/.config/assistant/tools/research.json"
  echo "Research: Gisa not found in $PROJECTS_DIR, so the research tools are off (set GISA_DIR to its folder)"
fi

# Pagbabasa (the suite's PDF reader) as a command, for text recognition of scanned PDFs: `pagbabasa ocr file.pdf`
# (the library's `library ocr` uses it). Tesseract's English and Filipino language files come from pacman.
SUITE_DIR="$([ -n "$GISA_DIR" ] && dirname "$GISA_DIR")"
if [ -n "$SUITE_DIR" ] && [ -f "$SUITE_DIR/pagbabasa/pagbabasa/ocr.py" ]; then
  PAG_PY="$SUITE_DIR/.venv/bin/python"; [ -x "$PAG_PY" ] || PAG_PY="$GISA_PY"
  printf '#!/usr/bin/env bash\n# Pagbabasa, the PDF reader (%s)\nPYTHONPATH="%s${PYTHONPATH:+:$PYTHONPATH}" exec "%s" -m pagbabasa "$@"\n' \
    "$SUITE_DIR/pagbabasa" "$SUITE_DIR/pagbabasa" "$PAG_PY" > "$HOME/.local/bin/pagbabasa"
  chmod 755 "$HOME/.local/bin/pagbabasa"
  sudo pacman -S --needed --noconfirm tesseract tesseract-data-eng tesseract-data-fil >/dev/null \
    && echo "Text recognition: pagbabasa ocr <file.pdf> (English + Filipino)" \
    || echo "Text recognition: couldn't install Tesseract (sudo pacman -S tesseract tesseract-data-eng)"
fi

# Files the AI may read (read-only) and where it saves drafts: your Obsidian vaults, projects, Documents and
# Isip home. Written once; edit it any time: jarvis data open files
FILES_CONF="$HOME/.config/assistant/files.json"
ISIP_HOME_DIR="$([ -f "$HOME/.config/adobo/isip-home" ] && cat "$HOME/.config/adobo/isip-home")"
# vaults can sit next to the projects folder (e.g. /mnt/storage/Vaults) or around the Isip home
VAULT_ROOTS=("${SEARCH_ROOTS[@]}" "$(dirname "$PROJECTS_DIR")" "${ISIP_HOME_DIR:-$HOME/Isip}")
echo "Looking for your Obsidian vaults in ${VAULT_ROOTS[*]} …"
# First run: vaults + projects + Documents + Isip home. Later runs only add vaults found since; nothing you
# removed from the list comes back except a vault. Drafts move into your main vault if they had nowhere better.
FOUND_VAULTS="$(python3 find_research.py vaults "${VAULT_ROOTS[@]}")"
# Jarvis may also CHANGE files on the storage drive ("write"; backed up first, undo with files_undo). Its own code
# and the model folder are always protected. The drive is added once; remove it from "write" to turn this off.
WRITE_DEFAULT=""
[ -n "${ST_MOUNT:-}" ] && [ "$ST_MOUNT" != "/" ] && WRITE_DEFAULT="$ST_MOUNT"
python3 - "$FILES_CONF" "$FOUND_VAULTS" "$WRITE_DEFAULT" "$REPO|${MODELS_DIR:-}" "$PROJECTS_DIR" "$HOME/Documents" "${ISIP_HOME_DIR:-$HOME/Isip}" <<'EOF'
import json, os, sys
path, found, write_default, protect, *extra = sys.argv[1:]
vaults = [os.path.realpath(l.strip()) for l in found.splitlines() if l.strip()]
try:
    conf = json.load(open(path))
except (OSError, ValueError):
    conf = None
first = conf is None
conf = conf or {}
fallback = os.path.realpath(os.path.expanduser("~/Documents/AI Drafts"))
read = [os.path.realpath(os.path.expanduser(r)) for r in conf.get("read", [])]
added = []
for d in vaults + (extra if first else []):
    d = os.path.realpath(os.path.expanduser(d))
    if not os.path.isdir(d) or any(d == r or d.startswith(r + os.sep) for r in read):
        continue
    read = [r for r in read if not r.startswith(d + os.sep)]   # a folder inside the new one is covered by it
    read.insert(len([r for r in read if r in vaults]) if d in vaults else len(read), d)   # vaults first
    added.append(d)
drafts = conf.get("drafts")
unused = not drafts or (os.path.realpath(drafts) == fallback and not (os.path.isdir(fallback) and os.listdir(fallback)))
if vaults and unused:
    drafts = os.path.join(vaults[0], "AI Drafts")
drafts = drafts or fallback
os.makedirs(os.path.dirname(path), exist_ok=True)
if "write" not in conf:
    conf["write"] = [os.path.realpath(write_default)] if write_default and os.path.isdir(write_default) else []
keep = [p for p in conf.get("protect", []) if p]
conf["protect"] = sorted(set(keep) | {os.path.realpath(p) for p in protect.split("|") if p})
with open(path, "w") as f:
    json.dump({**conf, "read": read, "drafts": drafts}, f, indent=2)
print("Files: the AI may read:" + "".join(f"\n  {r}" + ("  (new)" if r in added and not first else "") for r in read))
print(f"Files: drafts go to {drafts}   (edit the list: jarvis data open files)")
print("Files: Jarvis may change:" + ("".join(f"\n  {w}" for w in conf["write"]) or " nothing (add folders under \"write\")"))
EOF

# Your research library: your own index over what you gather. New material goes to <PARA vault>/Library; every
# vault's Clippings folder (Obsidian Web Clipper) is indexed too. Runs with Gisa's Python when there is one (PDFs).
mkdir -p "$HOME/.local/lib/jarvis"
install -m 644 library.py ai_web.py "$HOME/.local/lib/jarvis/"
LIB_PY="python3"; [ -n "$GISA_PY" ] && LIB_PY="$GISA_PY"
printf '#!/usr/bin/env bash\nexec "%s" "%s/.local/lib/jarvis/library.py" "$@"\n' "$LIB_PY" "$HOME" > "$HOME/.local/bin/library"
chmod 755 "$HOME/.local/bin/library"
# ai-bench: which local model picks Jarvis' tools best (runs nothing; see bench.py)
install -m 644 assistant.py bench.py "$HOME/.local/lib/jarvis/"
printf '#!/usr/bin/env bash\nexec python3 "%s/.local/lib/jarvis/bench.py" "$@"\n' "$HOME" > "$HOME/.local/bin/ai-bench"
chmod 755 "$HOME/.local/bin/ai-bench"
python3 - "$HOME/.config/assistant/library.json" "$FOUND_VAULTS" <<'EOF'
import json, os, sys
path, found = sys.argv[1:3]
try:
    conf = json.load(open(path))
except (OSError, ValueError):
    conf = {}
vaults = [l.strip() for l in found.splitlines() if l.strip()]
if not conf.get("inbox"):
    para = [v for v in vaults if "para" in os.path.basename(v).lower()]
    base = (para or vaults or [os.path.expanduser("~/Documents")])[0]
    conf["inbox"] = os.path.join(base, "Library")
conf.setdefault("folders", [])
conf.setdefault("embed_model", "nomic-embed-text")
os.makedirs(conf["inbox"], exist_ok=True)
json.dump(conf, open(path, "w"), indent=2)
print(f"Library: new material goes to {conf['inbox']}; every vault's Clippings folder is indexed too")
EOF

# Link to Surplus (finance-planner), if it's on this PC
mkdir -p "$HOME/.config/jarvis"
if [ -n "$FINANCE_DIR" ]; then
  install -m 755 finance.js "$HOME/.local/bin/finance"
  # Where Surplus keeps its data: the DATA_FILE its service runs with, else the one in
  # bot/.env (relative paths there are from bot/), else Surplus' default (~/SurplusData).
  SURPLUS_DATA_FILE="$(systemctl --user show surplus -p Environment --value 2>/dev/null \
    | tr ' ' '\n' | sed -n 's/^DATA_FILE=//p' | tail -1)"
  if [ -z "$SURPLUS_DATA_FILE" ] && [ -f "$FINANCE_DIR/bot/.env" ]; then
    SURPLUS_DATA_FILE="$(sed -n 's/^[[:space:]]*DATA_FILE[[:space:]]*=[[:space:]]*//p' "$FINANCE_DIR/bot/.env" \
      | tail -1 | tr -d '\r"'"'")"
    case "$SURPLUS_DATA_FILE" in ""|/*|~*) ;; *) SURPLUS_DATA_FILE="$FINANCE_DIR/bot/$SURPLUS_DATA_FILE" ;; esac
  fi
  # Keep your own settings in finance.json; set the Surplus folder this setup found (an
  # older install may point at a copy that's since moved) and the data file.
  python3 - "$HOME/.config/jarvis/finance.json" "$FINANCE_DIR" "$SURPLUS_DATA_FILE" <<'EOF'
import json, os, sys
path, fdir, data = sys.argv[1], sys.argv[2], sys.argv[3]
try:
    conf = json.load(open(path))
except (OSError, ValueError):
    conf = {}
conf["dir"] = fdir
conf.setdefault("url", "http://127.0.0.1:8787")
if data:
    conf["dataFile"] = data
with open(path, "w") as f:
    json.dump(conf, f, indent=2)
    f.write("\n")
EOF
  echo "Finance: linked to Surplus in $FINANCE_DIR"
  if [ -n "$SURPLUS_DATA_FILE" ]; then
    echo "Finance: reading Surplus data from $SURPLUS_DATA_FILE"
  fi
else
  rm -f "$HOME/.config/assistant/tools/finance.json" "$HOME/.config/assistant/tools/money_plans.json"
  echo "Finance: finance-planner not found in $PROJECTS_DIR, so the finance tools are off (set FINANCE_DIR to its folder)"
fi

if [ -f "$CONFIG" ] && [ -z "${MODEL_SET_BY_USER:-}" ] && grep -q '"model"' "$CONFIG"; then
  SAVED_MODEL="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["model"])' "$CONFIG")"
  # the fallback is only a stand-in: every run tries the main model again
  # an earlier default is replaced by the current one (ai-bench picked qwen3.5:9b)
  if [ "$SAVED_MODEL" != "$FALLBACK_MODEL" ] && ! printf "%s\n" $OLD_DEFAULT_MODELS | grep -qx "$SAVED_MODEL"; then MODEL="$SAVED_MODEL"; fi
fi
write_config() {
  python3 - "$CONFIG" "$1" <<'EOF'
import json, os, sys
path, model = sys.argv[1], sys.argv[2]
cfg = json.load(open(path)) if os.path.exists(path) else {"name": "Jarvis", "think": False, "num_ctx": 12288}
cfg["model"] = model
if cfg.get("num_ctx") == 8192:   # old default; more tools now need more room
    cfg["num_ctx"] = 12288
cfg.pop("ollama_url", None)   # the container sets this itself
json.dump(cfg, open(path, "w"), indent=2)
EOF
}
write_config "$MODEL"

# the commands: `ai` (talk to Jarvis; ai on/off for all the AI), `jarvis` (Jarvis on/off, data), ai-power (on/off)
install -m 755 ai.sh "$HOME/.local/bin/ai"
sed "s|@REPO@|$REPO|" power.sh > "$HOME/.local/bin/ai-power" && chmod 755 "$HOME/.local/bin/ai-power"
cat > "$HOME/.local/bin/jarvis" <<'EOF'
#!/usr/bin/env bash
#   jarvis on | off | status    Jarvis' chat only (Elmer, Gisa and reminders keep running; all AI: ai on | off)
#   jarvis data [open [name]]   where your data and memories live
#   jarvis <question>           ask Jarvis (same as: ai <question>)
case "$1" in
  data) shift; exec "$HOME/.local/bin/jarvis-data" "$@" ;;
  on|off|toggle|status)
    if [ $# -eq 1 ] || { [ $# -eq 2 ] && [ "$2" = --notify ]; }; then exec "$HOME/.local/bin/ai-power" persona jarvis "$@"; fi ;;
  -h|--help) sed -n '2,4p' "$0" | sed 's/^# *//'; exit 0 ;;
esac
exec "$HOME/.local/bin/ai" "$@"
EOF
chmod 755 "$HOME/.local/bin/jarvis"

# 3. Background services: the bridge, reminders every minute, morning agenda + health check
step "Setting up the bridge and timers"
mkdir -p "$HOME/.config/systemd/user"
cp systemd/*.service systemd/*.timer "$HOME/.config/systemd/user/"
systemctl --user daemon-reload
systemctl --user enable --now jarvis-reminders.timer jarvis-daily.timer jarvis-sync.timer jarvis-library.timer
systemctl --user enable jarvis-bridge.service
systemctl --user restart jarvis-bridge.service

# 4. Containers
step "Building and starting the containers"
cat > .env <<EOF
# Written by install.sh
COMPOSE_PATH_SEPARATOR=:
COMPOSE_FILE=compose.yaml${HAS_NVIDIA:+:compose.gpu.yaml}
JARVIS_UID=$(id -u)
JARVIS_GID=$(id -g)
HOST_HOME=$HOME
PROJECTS_DIR=$(cd "$PROJECTS_DIR" && pwd)
OLLAMA_VERSION=${OLLAMA_VERSION:-latest}
${MODELS_DIR:+MODELS_DIR=$MODELS_DIR}
EOF
mkdir -p docker/build
cp "$HOME/.local/bin/habit" docker/build/habit.py
# newer models need a newer model server; "latest" isn't re-downloaded on its own
$DOCKER compose pull ollama || echo "Couldn't update the model server image, using the one already here"
$DOCKER compose up -d --build

# 5. The model (downloaded through the allowlist proxy)
step "Downloading the model ($MODEL)"
for _ in $(seq 1 30); do $DOCKER exec jarvis-ollama ollama list >/dev/null 2>&1 && break; sleep 1; done
MODEL_HOME="${MODELS_DIR:-$($DOCKER info -f '{{.DockerRootDir}}')}"
FREE_GB="$(df -BG --output=avail "$MODEL_HOME" 2>/dev/null | tail -1 | tr -dc 0-9)"
echo "Free space where the model goes ($MODEL_HOME): ${FREE_GB:-?} GB (needs about 7 GB)"
explain_failure() {
  echo
  echo "---- Why the download failed ----"
  echo "Model server (last lines):"
  $DOCKER logs --tail 12 jarvis-ollama 2>&1 | sed 's/^/   /'
  echo "Blocked by the internet allowlist:"
  ($DOCKER logs jarvis-proxy 2>&1 | grep -E 'DENY|FAIL' | tail -5 | sed 's/^/   /') || true
  echo "Free space: $(df -h --output=avail "$MODEL_HOME" 2>/dev/null | tail -1) at $MODEL_HOME"
  echo "---------------------------------"
}
has_model() { $DOCKER exec jarvis-ollama ollama list 2>/dev/null | awk 'NR>1{print $1}' | grep -qx "$1"; }
if ! $DOCKER exec jarvis-ollama ollama pull "$MODEL" && has_model "$MODEL"; then
  echo "Couldn't check for a newer $MODEL, keeping the one already downloaded."
elif ! has_model "$MODEL"; then
  explain_failure
  echo "Couldn't get $MODEL, using $FALLBACK_MODEL for now (the next ./install.sh tries $MODEL again)"
  MODEL="$FALLBACK_MODEL"
  if ! $DOCKER exec jarvis-ollama ollama pull "$MODEL"; then
    explain_failure
    echo "The model couldn't be downloaded. Send the lines between the dashes above to fix it."
    exit 1
  fi
  write_config "$MODEL"
fi
# the main model works, so the stand-in only takes up space
if [ "$MODEL" != "$FALLBACK_MODEL" ] && has_model "$FALLBACK_MODEL"; then
  echo "Removing $FALLBACK_MODEL (no longer used)"
  $DOCKER exec jarvis-ollama ollama rm "$FALLBACK_MODEL" >/dev/null || true
fi
for old in $OLD_DEFAULT_MODELS; do
  if [ "$MODEL" != "$old" ] && has_model "$old"; then
    echo "Removing $old (no longer used)"; $DOCKER exec jarvis-ollama ollama rm "$old" >/dev/null || true
  fi
done
echo "Jarvis uses: $MODEL"

# Gisa's knowledge pool finds claims by meaning with a small embedding model (~270 MB; it fits next to the main one)
EMBED_MODEL="${EMBED_MODEL:-nomic-embed-text}"
if [ -n "$GISA_PY" ] && ! has_model "$EMBED_MODEL:latest" && ! has_model "$EMBED_MODEL"; then
  step "Downloading the embedding model for Gisa ($EMBED_MODEL)"
  $DOCKER exec jarvis-ollama ollama pull "$EMBED_MODEL" \
    || echo "Couldn't get $EMBED_MODEL: Gisa's knowledge pool still works, searching by words instead of meaning."
fi

# Gisa (and any app on this PC that talks to 127.0.0.1:11434) uses Jarvis' model with the same context size,
# so the GPU holds one model. Your notes folder and other Gisa settings are kept.
if [ -n "$GISA_PY" ]; then
  # keep a notes folder you already chose; otherwise find the folder that holds your source notes
  if [ -z "${GISA_NOTES:-}" ] && ! python3 -c 'import json, os, sys
d = json.load(open(sys.argv[1])).get("notes")
sys.exit(0 if d and os.path.isdir(d) else 1)' "$HOME/.gisa.json" 2>/dev/null; then
    [ -f "$HOME/.config/adobo/isip-home" ] && SEARCH_ROOTS+=("$(cat "$HOME/.config/adobo/isip-home")")
    echo "Looking for your source notes in ${SEARCH_ROOTS[*]} …"
    GISA_NOTES="$(python3 find_research.py notes "${SEARCH_ROOTS[@]}")"
  fi
  python3 - "$HOME/.gisa.json" "$CONFIG" "${GISA_NOTES:-}" <<'EOF'
import json, sys
path, jarvis, notes = sys.argv[1:4]
try:
    cfg = json.load(open(path))
except (OSError, ValueError):
    cfg = {}
j = json.load(open(jarvis))
cfg.update(model=j["model"], num_ctx=j.get("num_ctx", 12288), host="http://127.0.0.1:11434")
cfg.setdefault("embed_model", "nomic-embed-text")
if notes:
    cfg["notes"] = notes
json.dump(cfg, open(path, "w"), indent=2)
print(f"Gisa uses: {cfg['model']} (shared with Jarvis)")
print(f"Gisa's notes folder: {cfg.get('notes') or 'none found yet: new notes go to your Isip home, in Sources/'}")
print("  Gisa also searches every Isip skill's notes folder. To choose another: GISA_NOTES=/path ./install.sh")
EOF
fi

# 6. Desktop tiles (KDE Plasma): Jarvis Agenda and Jarvis PC Health
if command -v kpackagetool6 >/dev/null 2>&1; then
  for w in widgets/*/; do
    kpackagetool6 -t Plasma/Applet -u "$w" >/dev/null 2>&1 || kpackagetool6 -t Plasma/Applet -i "$w" >/dev/null
  done
  echo "Installed desktop tiles: Jarvis Agenda, Jarvis PC Health (right-click desktop > Add Widgets)"
fi

# App launcher entry
mkdir -p "$HOME/.local/share/applications"
rm -f "$HOME/.local/share/applications/assistant.desktop"
# the desktop app: its own window when a Python with Qt WebEngine is found (the system's, or the Adobo suite's),
# otherwise it opens in the browser
cat > "$HOME/.local/bin/jarvis-app" <<EOF
#!/usr/bin/env bash
# jarvis-app: Jarvis as a desktop app (chat + every tool as a form). --browser opens it in the browser.
for py in python3 "$PROJECTS_DIR/Adobo-Suite/.venv/bin/python"; do
  if command -v "\$py" >/dev/null 2>&1 && "\$py" -c "import PySide6.QtWebEngineWidgets" 2>/dev/null; then
    exec "\$py" "$REPO/app/jarvis_app.py" "\$@"
  fi
done
exec python3 "$REPO/app/jarvis_app.py" "\$@"
EOF
chmod 755 "$HOME/.local/bin/jarvis-app"
mkdir -p "$HOME/.local/share/icons/hicolor/scalable/apps"
cp "$REPO/app/static/jarvis.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/jarvis-app.svg"
cat > "$HOME/.local/share/applications/jarvis-app.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Jarvis
Comment=Chat with Jarvis and Elmer, and run every tool as a form
Exec=$HOME/.local/bin/jarvis-app
Icon=jarvis-app
Terminal=false
Categories=Utility;
StartupWMClass=jarvis-app
EOF
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
cat > "$HOME/.local/share/applications/jarvis.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Jarvis (terminal)
Comment=Local AI assistant in a terminal
Exec=konsole --hide-menubar -e $HOME/.local/bin/ai
Icon=internet-chat
Terminal=false
Categories=Utility;
EOF
# one click in the app menu: frees the GPU for games, or brings Jarvis back
cat > "$HOME/.local/share/applications/jarvis-toggle.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=AI On/Off
Comment=Turn all the AI (Jarvis, Elmer, Gisa) off to free the GPU for games, or back on
Exec=$HOME/.local/bin/ai-power all toggle --notify
Icon=system-shutdown
Terminal=false
Categories=Utility;
Keywords=game;gpu;stop;start;
EOF

# 7. Check
step "Checking everything"
$DOCKER exec -i jarvis-assistant ai --check || true

echo
if [ -n "${NEED_RELOGIN:-}" ]; then
  echo "Almost done: log out and back in once (you were added to the 'docker' group), then type: ai"
else
  echo "Done. Type 'ai' in a terminal, or open 'Jarvis' from the app menu."
fi
echo "Tip: register your projects with:  planner project scan $PROJECTS_DIR"
echo "Optional: reminders on your phone (planner discord set …) and Google Calendar sync"
echo "          (planner google setup …): see README.md."
# Make sure the shell can find the commands in ~/.local/bin (zsh, bash and fish), once
# zsh reads "?" and "*" in a question as file patterns ("no matches found"), so the chat commands skip that
if [ -f "$HOME/.zshrc" ]; then
  for c in ai jarvis $(ls personas); do
    grep -qs "alias $c='noglob $c'" "$HOME/.zshrc" && continue
    grep -qs "# Jarvis: ask questions without quotes" "$HOME/.zshrc" || \
      printf '\n# Jarvis: ask questions without quotes (no "?" filename matching)\n' >> "$HOME/.zshrc"
    printf "alias %s='noglob %s'\n" "$c" "$c" >> "$HOME/.zshrc"
  done
fi
add_to_path() {
  local line='export PATH="$HOME/.local/bin:$PATH"' added=""
  for rc in "$HOME/.zshrc" "$HOME/.bashrc"; do
    if [ -f "$rc" ] && ! grep -qs '.local/bin' "$rc"; then
      printf '\n# added by the Jarvis / habit tracker installer\n%s\n' "$line" >> "$rc"; added=1
    fi
  done
  if command -v fish >/dev/null 2>&1; then
    mkdir -p "$HOME/.config/fish/conf.d"
    [ -f "$HOME/.config/fish/conf.d/local-bin.fish" ] || { echo 'fish_add_path -g $HOME/.local/bin' > "$HOME/.config/fish/conf.d/local-bin.fish"; added=1; }
  fi
  case ":$PATH:" in
    *":$HOME/.local/bin:"*) ;;
    *) echo; echo "Open a new terminal (or run: source ~/.zshrc) so the new commands are found." ;;
  esac
}
add_to_path
