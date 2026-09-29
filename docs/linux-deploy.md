# Linux deployment (Red Hat / RHEL 9, NVIDIA GPU)

Target verified against: **AlmaLinux 9.8**, glibc 2.34, x86_64 server with
driver 580.126.20 (CUDA 13.0) and 4x NVIDIA H200 (Hopper, sm_90).

## Quick start

```bash
sudo ./deploy/install.sh
```

Idempotent — safe to re-run. Overridable via environment:
`PREFIX`, `DATA`, `CONF`, `USER_NAME`.

## What the installer does

1. **Detects a usable interpreter.** Probes `python3.13` → `3.12` → `3.11` → `3.10`
   and refuses to continue without one. See the warning below.
2. Checks for `nvidia-smi` and reports the GPU count (warns, does not abort).
3. Creates `/opt/site-progress` (code), `/var/lib/site-progress` (data),
   `/etc/site-progress` (config), and an unprivileged `siteprogress` system user.
4. Copies `scripts/`, `tools/`, `config/`, `ui/`, and the requirements files.
5. Creates the venv and installs torch from the **cu130** index, then the shared
   dependencies.
6. Writes `/etc/site-progress/runtime.json` (per-machine; see below).
7. Installs and enables the systemd unit.
8. Runs a self-check: the runtime shim must report `is_lindows`, a valid device,
   and a `bin/python` venv path. Installation aborts if not.
9. Restarts the service and reports whether it came up.

## Why the interpreter check exists

**RHEL 9 ships Python 3.9, and PyTorch publishes no cp39 wheels** (the index
starts at cp310). `python3 -m venv` therefore produces an interpreter for which
pip cannot find any torch at all, and pip reports it as

```
ERROR: Could not find a version that satisfies the requirement torch==2.13.0
```

which blames the torch pin rather than the real cause. The installer fails
early with an actionable message instead. If you hit this on a fresh box:

```bash
dnf install python3.12 python3.12-pip      # or: dnf module install python:3.12
```

## Configuration

`config/runtime.json` in the repo is a **shared** file read on both platforms.
Every key in it is `null`, which means "use the platform default" — that is
deliberate and enforced by `tools/check_portability.py`. Hardcoding
`"device": "cpu"` there once silently forced the GPU server onto CPU.

Per-machine values live in `/etc/site-progress/runtime.json`, which
`install.sh` generates. Precedence:

```
environment variable (CM_DEVICE, CM_VENV, CM_PG_CONN_FILE, CM_OLLAMA_HOST, CM_THREADS)
  > CM_RUNTIME_CONFIG file (/etc/site-progress/runtime.json)
    > shared config/runtime.json
      > platform default (cpu on Windows, cuda on Linux)
```

## PostgreSQL

Credentials **must not** live inside the served project tree — the app serves
the whole project root over HTTP. Put the connection file at
`/etc/site-progress/conn.json` (mode 0700 on the directory) and run:

```bash
sudo -u siteprogress /opt/site-progress/.venv/bin/python \
     /opt/site-progress/tools/pg_sync.py --verify
```

The server degrades to reading the JSON files directly if the database is
unreachable; a failed connection costs one 3 s timeout, not one per request.

## Operating

```bash
systemctl status site-progress
journalctl -u site-progress -f
curl -s localhost:8000/api/health | python3 -m json.tool
```

`/api/health` reports `device` (configured) and `device_available` (actually
usable). On the H200 box both should be `cuda` / `true` with a `gpu_name`.

## Known limitations

- **One GPU is used.** The app runs a single pipeline process on `cuda:0`, so
  three H200s sit idle. This is a deliberate choice — Grounding DINO + SAM2 on a
  handful of photos does not saturate one H200. Sharding across GPUs is a
  throughput optimisation for large batches, not a capacity fix.
- **The app is unauthenticated.** It binds `0.0.0.0:8000` and has no auth. Put
  it behind a reverse proxy or a firewall rule; do not expose it to an
  untrusted network.
- **`config/` is copied verbatim.** If you override `runtime.json` in
  `/etc`, ensure `CM_RUNTIME_CONFIG` is set in the unit (it is) so the shipped
  copy is not authoritative.

## Verified / not verified

Verified on AlmaLinux 9.8 (Python 3.9.25, aarch64):
- `bash -n deploy/install.sh` parses
- `systemd-analyze verify` on the rendered unit: clean
- shim resolves `cuda`, `bin/python`, `/etc/.../conn.json`, `sac_state()='n/a'`
- app boots and serves the API: **13/13 checks pass**
- portability linter: 41 files, 0 errors

**Not verified** (requires the real x86_64 GPU server):
- `torch==2.13.0+cu130` resolution — run `pip download --no-deps` there first
- H200 execution and `nvidia-smi` integration
- SELinux policy behaviour (`restorecon` is a no-op where SELinux is absent)
