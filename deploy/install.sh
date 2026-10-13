#!/usr/bin/env bash
# Site Progress - Linux deployment installer.
#
# Target: Red Hat Enterprise Linux 9 (AlmaLinux 9 verified), x86_64, NVIDIA GPU.
# Idempotent: safe to re-run; existing config and data are preserved.
#
#   sudo ./deploy/install.sh
#
# Why this probes for an interpreter instead of using python3: RHEL 9 ships
# python3.9 and torch publishes NO cp39 wheels (the index starts at cp310).
# A venv built from python3 yields an interpreter pip cannot find any torch
# for, and pip blames the torch pin rather than the interpreter.
set -euo pipefail

PREFIX="${PREFIX:-/opt/site-progress}"
DATA="${DATA:-/var/lib/site-progress}"
CONF="${CONF:-/etc/site-progress}"
USER_NAME="${USER_NAME:-siteprogress}"
SERVICE="site-progress"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

log()  { printf '\033[1;34m[install]\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*" >&2; }
die()  { printf '\033[1;31m[fatal]\033[0m %s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -eq 0 ] || die "must run as root (try: sudo $0)"

# ---------------------------------------------------------------- interpreter
# torch 2.13 ships cp310-cp314 only. Accept the newest available; never fall
# back to a bare "python3", which may be 3.9.
find_python() {
    local c
    for c in python3.13 python3.12 python3.11 python3.10; do
        if command -v "$c" >/dev/null 2>&1; then
            if "$c" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)'; then
                printf '%s' "$c"
                return 0
            fi
        fi
    done
    return 1
}

PYTHON="$(find_python || true)"
if [ -z "$PYTHON" ]; then
    cat >&2 <<'EOF'
[fatal] No CPython >= 3.10 found.

This project cannot run on RHEL 9's default python3 (3.9): PyTorch publishes no
cp39 wheels, so pip reports a confusing "no matching distribution" error
against the torch requirement rather than the real problem.

Install a supported interpreter, e.g.:
    dnf install python3.12 python3.12-pip
  (or use a module stream:  dnf module install python:3.12)

Then re-run this script.
EOF
    exit 1
fi
log "interpreter: $PYTHON ($("$PYTHON" -V 2>&1))"

# ------------------------------------------------------------------ preflight
if ! command -v nvidia-smi >/dev/null 2>&1; then
    warn "nvidia-smi not found - the app will start but analysis will fail."
    warn "Install the NVIDIA driver before production use."
else
    log "GPU: $(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | wc -l) x $(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1)"
fi

# ------------------------------------------------------------------ layout
log "installing to $PREFIX (data: $DATA, config: $CONF)"
install -d -m 0755 "$PREFIX"
install -d -m 0750 "$DATA" "$CONF"
install -d -m 0750 "$DATA/projects" "$DATA/outputs" "$DATA/uploads"

# Service account: never root, and never a user home (SELinux).
if ! id -u "$USER_NAME" >/dev/null 2>&1; then
    useradd --system --home-dir "$DATA" --shell /sbin/nologin "$USER_NAME"
    log "created system user $USER_NAME"
fi

# ------------------------------------------------------------------ code
log "copying application code"
for d in scripts tools config ui site_progress; do
    if [ -d "$SRC_DIR/$d" ]; then
        rm -rf "${PREFIX:?}/$d"
        cp -a "$SRC_DIR/$d" "$PREFIX/$d"
    fi
done
cp -a "$SRC_DIR/requirements.txt" "$PREFIX/requirements.txt" 2>/dev/null || true
if [ -d "$SRC_DIR/requirements" ]; then
    rm -rf "${PREFIX:?}/requirements"
    cp -a "$SRC_DIR/requirements" "$PREFIX/requirements"
fi
chown -R "$USER_NAME":"$USER_NAME" "$PREFIX"

# ------------------------------------------------------------------ venv
VENV="$PREFIX/.venv"
if [ ! -x "$VENV/bin/python" ]; then
    log "creating virtualenv at $VENV"
    "$PYTHON" -m venv "$VENV"
else
    log "reusing existing virtualenv"
fi
VPY="$VENV/bin/python"
"$VPY" -m pip install --quiet --upgrade pip setuptools wheel

log "installing torch from the cu130 index (large download)"
"$VPY" -m pip install --quiet -r "$PREFIX/requirements/linux-cuda.txt"
log "installing shared dependencies"
"$VPY" -m pip install --quiet -r "$PREFIX/requirements.txt"

mkdir -p "$DATA/projects"
chown -R "$USER_NAME":"$USER_NAME" "$DATA" "$CONF"
chmod -R g+rwX "$DATA" "$CONF"

# ------------------------------------------------------------------ config
# Per-machine runtime overlay, generated rather than shipped: config/runtime.json
# is read on BOTH platforms, so a literal device value in the shipped copy would
# override the platform default on the machine it did not mean for.
#
# Device is set to "auto" unless a GPU was actually detected above, so the
# overlay never asserts a capability the box does not have. "auto" resolves
# from /dev/nvidia* or nvidia-smi at runtime; the preflight at the end of this
# script is what confirms the final choice is usable.
if [ ! -f "$CONF/runtime.json" ]; then
    if command -v nvidia-smi >/dev/null 2>&1 || [ -e /dev/nvidia0 ]; then
        DETECTED_DEVICE="auto"   # a GPU is here; let the shim confirm torch sees it
    else
        DETECTED_DEVICE="cpu"    # no GPU at all - say so rather than implying CUDA
    fi
    cat > "$CONF/runtime.json" <<EOF
{
  "device": "$DETECTED_DEVICE",
  "threads": 0,
  "venv_dir": "$VENV",
  "pg_conn_file": "$CONF/conn.json",
  "ollama_host": "http://127.0.0.1:11434"
}
EOF
    chown "$USER_NAME":"$USER_NAME" "$CONF/runtime.json"
    chmod 0640 "$CONF/runtime.json"
    log "wrote $CONF/runtime.json (device=$DETECTED_DEVICE)"
else
    log "keeping existing $CONF/runtime.json"
fi
# Credentials must never sit inside the served project tree.
chmod 0700 "$CONF"

# ------------------------------------------------------------------ systemd
log "installing systemd unit"
sed -e "s|@PREFIX@|$PREFIX|g" \
    -e "s|@USER@|$USER_NAME|g" \
    -e "s|@CONF@|$CONF|g" \
    "$SRC_DIR/deploy/site-progress.service.in" > "/etc/systemd/system/$SERVICE.service"
chmod 0644 "/etc/systemd/system/$SERVICE.service"
systemctl daemon-reload
systemctl enable "$SERVICE" >/dev/null 2>&1 || warn "systemctl enable failed (container?)"

# SELinux: let the service exec its venv and write its data dir. Non-fatal
# where SELinux is absent (containers, WSL, permissive mode).
if command -v restorecon >/dev/null 2>&1; then
    restorecon -R "$PREFIX" "$DATA" "$CONF" 2>/dev/null || true
fi

# ------------------------------------------------------------------ verify
# Fail the install if the shim does not resolve the Linux layout. Catching this
# here is far cheaper than discovering it on first job submission.
log "verifying installation"
"$VPY" - "$PREFIX" <<'PYEOF' || die "runtime self-check failed"
import sys
sys.path.insert(0, sys.argv[1] + "/scripts")
import runtime_env as RT
d = RT.describe()
for k in ("platform", "device", "python", "venv_python", "pg_conn_file"):
    print(f"  {k:14} {d[k]}")
assert d["is_linux"], "runtime_env did not detect Linux"
assert d["device"] in ("cpu", "cuda"), f"bad device {d['device']!r}"
assert d["venv_python"].endswith("bin/python"), f"not a Linux venv: {d['venv_python']}"
PYEOF

# Download detectors, segmenters, and appropriate local VLM checkpoints
log "downloading pipeline model checkpoints and pulling local VLM"
su -s /bin/bash "$USER_NAME" -c "'$VPY' '$PREFIX/tools/download_models.py' --vlm" || warn "Some model downloads had warnings or Ollama was offline - continuing"

# Full preflight: real GPU discovery, torch build vs driver, kernel coverage.
# --require-cuda makes a silent CPU fallback an install failure on a GPU box.
PF_FLAGS="--require-cuda"
if [ "${ALLOW_CPU:-0}" = "1" ]; then
    warn "ALLOW_CPU=1 - GPU not required for this install"
    PF_FLAGS=""
fi
if ! "$VPY" "$PREFIX/tools/preflight.py" $PF_FLAGS; then
    die "preflight failed - see the errors above.
    Fix them, or set ALLOW_CPU=1 to accept CPU-only operation."
fi

log "restarting service"
systemctl restart "$SERVICE" || warn "systemctl restart failed - see journalctl"
sleep 2
if systemctl is-active --quiet "$SERVICE"; then
    log "service is active"
else
    warn "service is NOT active - inspect: journalctl -u $SERVICE -n 50"
fi

cat <<EOF

Installation complete.

  app       : http://<host>:8000/ui/
  code      : $PREFIX
  data      : $DATA
  config    : $CONF
  logs      : journalctl -u $SERVICE -f
  stop      : systemctl stop $SERVICE

Next: place a PostgreSQL connection file at $CONF/conn.json, then
      sudo -u $USER_NAME $VPY $PREFIX/tools/pg_sync.py --verify
EOF
