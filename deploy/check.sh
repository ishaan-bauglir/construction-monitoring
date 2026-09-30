#!/usr/bin/env bash
# Read-only server verification. The "can this box actually run this?" gate.
#
# Deliberately safe for a shared production machine:
#   * no sudo, no root, nothing installed
#   * writes only its own report file
#   * touches no service, no /etc, no /opt
#   * downloads nothing (the wheel check is a resolve, not an install)
#
# Every line is a live probe, so the report is evidence rather than opinion.
# Read it top to bottom; the verdict and exit code are at the bottom.
#
#   bash deploy/check.sh          # from anywhere in the repo
#   echo $?                      # 0 = ready, 1 = something is not
#
# NOTE: not `set -e`. A failed check must not abort the report - the whole
# point is to see everything that is wrong in one pass.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPORT="$ROOT/deploy/check_report.txt"
BAR="======================================================================"
# A real model file: the resolve endpoint 302s to the CDN that actually holds
# the bytes, so this exercises the full path rather than just the metadata
# host. The CDN hostname changes over time, so it is discovered from the
# redirect instead of being hardcoded here.
MODEL_URL="https://huggingface.co/IDEA-Research/grounding-dino-tiny/resolve/main/model.safetensors"

ok()   { printf '  [ OK ] %s\n' "$1"; }
bad()  { printf '  [FAIL] %s\n' "$1"; }
warn() { printf '  [WARN] %s\n' "$1"; }
info() { printf '  [ -- ] %s\n' "$1"; }

FAILS=0
fail() { printf '  [FAIL] %s\n' "$1"; FAILS=$((FAILS + 1)); }

exec > >(tee "$REPORT") 2>&1

echo "$BAR"
echo " Site Progress - server check (read-only)"
echo " $ROOT"
echo "$BAR"

# ---------------------------------------------------------------- 1. host
echo
echo "$BAR"
echo " 1. HOST"
echo "$BAR"
info "os      $(uname -srm 2>/dev/null)"
info "distro  $(cat /etc/redhat-release 2>/dev/null || head -1 /etc/os-release 2>/dev/null)"
info "cores   $(nproc 2>/dev/null)"
info "user    $(id -un 2>/dev/null)"
df -h "$ROOT" 2>/dev/null | tail -1 | sed 's/^/  [ -- ] disk    /'

# --------------------------------------------------------- 2. interpreter
echo
echo "$BAR"
echo " 2. INTERPRETER"
echo "$BAR"
# torch 2.13 publishes cp310-cp314 wheels only. On RHEL 9 the system python3 is
# 3.9, and pip then reports the failure against the torch pin rather than the
# interpreter - the most confusing part of deploying here.
# Prefer the venv the project would actually use. CM_VENV is the shim's own
# override, so honour it before falling back to <repo>/.venv. Without this the
# script imports whatever torch the SYSTEM python happens to carry, and a box
# with a stale torch in it looks broken when the app itself is fine - which is
# exactly the false failure this section would otherwise report.
venv_python_path() {
  local v="${CM_VENV:-}"
  if [ -n "$v" ]; then
    case "$v" in
      /*) printf '%s' "$v/bin/python" ;;
      *)  printf '%s' "$ROOT/$v/bin/python" ;;
    esac
  elif [ -x "$ROOT/.venv/bin/python" ]; then
    printf '%s' "$ROOT/.venv/bin/python"
  fi
}

pick_python() {
  local c
  for c in "$(venv_python_path)" python3.14 python3.13 python3.12 python3.11 python3.10 python3; do
    [ -n "$c" ] || continue
    command -v "$c" >/dev/null 2>&1 || continue
    if "$c" -c 'import sys;raise SystemExit(0 if sys.version_info>=(3,10) else 1)' 2>/dev/null; then
      printf '%s' "$c"; return 0
    fi
  done
  return 1
}

PY="$(pick_python || true)"
if [ -z "$PY" ]; then
  fail "no Python >= 3.10 found (torch has no cp39 wheels at all)"
  PY=""
else
  ok "interpreter  $PY ($("$PY" -V 2>&1))"
  if "$PY" -m pip --version >/dev/null 2>&1; then
    ok "pip          $("$PY" -m pip --version 2>&1 | head -1 | cut -d' ' -f1-2)"
  else
    fail "no pip for that interpreter - install the matching <ver>-pip package, or use uv"
  fi
fi

# ------------------------------------------------------------------ 3. GPU
echo
echo "$BAR"
echo " 3. GPU"
echo "$BAR"
if command -v nvidia-smi >/dev/null 2>&1; then
  NGPU="$(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | wc -l | tr -d ' ')"
  DRV="$(nvidia-smi --query-gpu=driver_version --format=csv,noheader 2>/dev/null | head -1)"
  CAP="$(nvidia-smi --query-gpu=compute_cap --format=csv,noheader 2>/dev/null | head -1)"
  ok "nvidia-smi   $NGPU x $(nvidia-smi --query-gpu=name --format=csv,noheader 2>/dev/null | head -1)"
  info "driver       $DRV"
  info "compute cap  $CAP"
  if [ -n "$PY" ] && "$PY" -c 'import torch' >/dev/null 2>&1; then
    ok "torch        $("$PY" -c 'import torch;print(torch.__version__)' 2>&1)"
    info "cuda avail   $("$PY" -c 'import torch;print(torch.cuda.is_available())' 2>&1)"
  else
    info "torch        not installed yet (expected before the first install)"
  fi
else
  fail "nvidia-smi not found - the driver is not installed or not on PATH"
fi


# ------------------------------------------------------------- 4. wheel gate
echo
echo "$BAR"
echo " 4. WHEEL GATE  (the cu130 pin, resolved but NOT installed)"
echo "$BAR"
if [ -n "$PY" ]; then
  # The step the runbook calls most likely to fail, and the one that was never
  # testable from a laptop: it asks the index whether a wheel exists for THIS
  # interpreter and architecture, and downloads nothing.
  ( cd "$ROOT" && "$PY" tools/preflight.py --color=never --check-deps )
  rc=$?
  if [ "$rc" -eq 0 ]; then
    ok "preflight reported no errors"
  else
    fail "preflight exit $rc - the reason is in the section above"
  fi
else
  fail "skipped: no usable interpreter (see section 2)"
fi

# --------------------------------------------------------------- 5. network
echo
echo "$BAR"
echo " 5. NETWORK  (can the box fetch the weights and the wheels?)"
echo "$BAR"
if ! command -v curl >/dev/null 2>&1; then
  warn "curl not installed - cannot test egress from here"
else
  code() { curl -sS -o /dev/null -m 12 -w '%{http_code}' "$1" 2>/dev/null; }

  for host in "https://github.com" "https://huggingface.co" "https://download.pytorch.org/whl/cu130/"; do
    c="$(code "$host")"
    case "$c" in
      000|"") fail "$host unreachable (000) - blocked or no route" ;;
      *)      ok "$(printf '%-46s HTTP %s' "$host" "$c")" ;;
    esac
  done

  # The real test: follow the redirect for an actual weight file. Metadata on
  # huggingface.co can be reachable while the CDN holding the bytes is blocked,
  # and only following the redirect shows that.
  res="$(curl -sSL -m 25 -r 0-1023 -o /dev/null -w '%{http_code} %{url_effective}' "$MODEL_URL" 2>/dev/null)"
  c="${res%% *}"
  final="${res#* }"
  host="$(printf '%s' "$final" | sed -E 's#^[a-z]+://([^/]+)/.*#\1#')"
  case "$c" in
    200|206)
      if [ -n "$host" ] && [ "$host" != "huggingface.co" ]; then
        ok "model CDN   reachable via $host (HTTP $c)"
      else
        warn "model fetch HTTP $c with no CDN redirect - weights may be served inline"
      fi
      ;;
    000|"") fail "model weight fetch failed (000) - the CDN is blocked" ;;
    403)    fail "model weight fetch 403 - egress policy is denying the CDN" ;;
    *)      fail "model weight fetch HTTP $c (expected 206 or 200)" ;;
  esac
fi

# ---------------------------------------------------------------- 6. verdict
echo
echo "$BAR"
echo " 6. VERDICT"
echo "$BAR"
echo " report saved to $REPORT"
if [ "$FAILS" -eq 0 ]; then
  echo " VERDICT: PASS - this box can run the pipeline."
  exit 0
fi
echo " VERDICT: FAIL - $FAILS check(s) failed (listed as [FAIL] above)."
echo
echo " Do NOT run deploy/install.sh until these are resolved; it creates a"
echo " system user, installs a boot service, and restarts it."
exit 1
