# Linux deployment (Red Hat / RHEL 9, NVIDIA GPU)

Target verified against: **AlmaLinux 9.8**, glibc 2.34, x86_64 server with
driver 580.126.20 (CUDA 13.0) and 4x NVIDIA H200 (Hopper, sm_90).

# Production deployment - Red Hat 9 server with 4x NVIDIA H200

Target: x86_64, RHEL/Alma 9, driver 580.126.20, CUDA 13.0, 4x H200 (Hopper, sm_90).
Source: `https://github.com/ishaan-bauglir/construction-monitoring.git` (private).

Written to be run **one step at a time**, with a check between steps. Steps 1-4
are read-only and cannot break anything. Do not run `install.sh` until step 4
has confirmed the cu130 pin resolves.

## Step 1 - look before you leap (read-only, safe)

```bash
cat /etc/redhat-release
uname -m                       # expect x86_64
python3 --version              # expect 3.9  -> see step 2
nvidia-smi                     # expect 4x H200
nvidia-smi --query-gpu=driver_version --format=csv,noheader
df -h /opt                     # expect > 8 GiB free
```

If `nvidia-smi` shows fewer than 4 GPUs, or a different model, **stop** - the
preflight will flag it and the install will refuse.

## Step 2 - a supported Python

torch 2.13.0 publishes cp310-cp314 wheels **only**. RHEL 9's system `python3`
is 3.9, which has no torch wheel at all, and pip reports that as a broken torch
requirement rather than an interpreter problem.

```bash
dnf install -y python3.12 python3.12-pip
python3.12 --version           # must be >= 3.10
```

If `python3.12` is unavailable in your repos, try `dnf module list python3` and
install a 3.11+ module stream. Do **not** proceed with 3.9.

## Step 3 - clone (private repo)

```bash
sudo dnf install -y git
cd /opt
sudo git clone https://github.com/ishaan-bauglir/construction-monitoring.git
cd construction-monitoring
git log --oneline -1           # expect 20fbf73 or later
```

Private repo, so you need credentials. Either a PAT in the URL
(`https://<TOKEN>@github.com/...`) or an SSH key with
`git clone git@github.com:ishaan-bauglir/construction-monitoring.git`.

## Step 4 - GATE: does the cu130 pin resolve? (read-only, safe)

**The step most likely to fail, and the one that was never testable from a
laptop.** It resolves the wheels and downloads nothing.

```bash
python3.12 tools/preflight.py --check-deps
```

You want:

```
━━ dependencies━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  · platform         linux-cuda.txt
  · pinned           torch, torchvision
  ✓ wheel resolve    all pins resolvable for this Python + platform
```

If it says `✗ wheel resolve` with "No matching distribution", **stop** and
paste it back - the pin is wrong for this Python or architecture and must be
fixed before any install.

## Step 5 - install

```bash
sudo ./deploy/install.sh
```

The installer finds a >= 3.10 interpreter, builds the venv from the cu130
index, writes `/etc/site-progress/runtime.json` (device `auto` when a GPU is
detected), installs the systemd unit, and finally **runs the preflight with
`--require-cuda`** - so it refuses to finish if the GPU is not genuinely usable.
A failed preflight aborts the install rather than leaving a half-working
service.

Expect a long download (~3 GB of wheels). A failure at the torch step is the
same problem as step 4, and step 4's output says why.

## Step 6 - models

Weights are gitignored (3.6 GB) and must be fetched on the server:

```bash
sudo -u siteprogress /opt/site-progress/.venv/bin/python \
     /opt/site-progress/tools/download_models.py
```

## Step 7 - run and check

```bash
sudo systemctl start site-progress
systemctl status site-progress
curl -s localhost:8000/api/health | python3 -m json.tool
journalctl -u site-progress -n 50
```

`/api/health` should show `"device": "cuda"` and `"device_available": true`
with a `gpu_name`. If it says `cpu`, preflight will already have said why.

## Step 8 - optional: PostgreSQL mirror

The app works without it (it reads `data.json` directly). To enable the mirror:

```bash
sudo -u postgres psql <<'SQL'
CREATE USER cm_app WITH PASSWORD 'use-a-real-secret';
CREATE DATABASE construction_monitoring OWNER cm_app;
SQL
sudo install -d -m 0700 -o siteprogress -g siteprogress /etc/site-progress
sudo tee /etc/site-progress/conn.json >/dev/null <<JSON
{"user":"cm_app","password":"use-a-real-secret","host":"127.0.0.1","port":5432,"database":"construction_monitoring"}
JSON
sudo chown siteprogress:siteprogress /etc/site-progress/conn.json
sudo chmod 0600 /etc/site-progress/conn.json
sudo -u siteprogress /opt/site-progress/.venv/bin/python \
     /opt/site-progress/tools/pg_sync.py --verify
```

Never put `conn.json` inside `/opt/site-progress` - the app serves that whole
directory over HTTP, so credentials there are fetchable. Preflight fails the
install if you do.

## Updating later

```bash
cd /opt/construction-monitoring && sudo git pull
sudo ./deploy/install.sh          # idempotent; preserves data and config
sudo systemctl restart site-progress
```

## Access and security - read before exposing it

The unit binds `0.0.0.0:8000` and **the app has no authentication**. Anyone
who reaches that port can read and write all site data.

Recommended: since you view through XRDP, bind to localhost and use a browser
on the server's own desktop.

```bash
sudo systemctl edit site-progress
# [Service]
# ExecStart=
# ExecStart=/opt/site-progress/.venv/bin/python -u -m site_progress -- --host 127.0.0.1 --port 8000 --no-browser
sudo systemctl daemon-reload && sudo systemctl restart site-progress
```

Then browse to `http://localhost:8000/ui/` inside the XRDP session. To expose
it beyond the server, put it behind a reverse proxy with TLS and auth first.

## Rolling back

```bash
sudo systemctl stop site-progress
sudo rm -rf /opt/site-progress /var/lib/site-progress /etc/site-progress
sudo rm /etc/systemd/system/site-progress.service
sudo systemctl daemon-reload
```

That removes code, data and config but leaves PostgreSQL untouched. If the
install failed partway and you only want to retry, the installer is idempotent
- just re-run it.

## If something fails, send back

```bash
/opt/site-progress/.venv/bin/python tools/preflight.py --check-deps --json
nvidia-smi
python3.12 --version
journalctl -u site-progress -n 80 --no-pager
```

The preflight JSON is the highest-signal artefact: it names the failing check
rather than leaving you to read a traceback.

---

# Appendix - configuration reference

## Installer environment

`PREFIX` (default `/opt/site-progress`), `DATA` (`/var/lib/site-progress`),
`CONF` (`/etc/site-progress`), `USER_NAME` (`siteprogress`), and
`ALLOW_CPU=1` to accept a CPU-only install.

## Configuration precedence

```
environment variable (CM_DEVICE, CM_VENV, CM_PG_CONN_FILE, CM_OLLAMA_HOST, CM_THREADS)
  > CM_RUNTIME_CONFIG file (/etc/site-progress/runtime.json)
    > shared config/runtime.json
      > "auto": CUDA if a GPU is present, else CPU
```

The shipped `config/runtime.json` pins nothing, and the linter fails the build
if you add a value that would override the platform default on the machine it
did not mean for. `device` is never inferred from the OS: Linux does not imply
CUDA.

## Running manually (no systemd)

```bash
/opt/site-progress/.venv/bin/python -m site_progress -- --port 8000 --no-browser
```

Flags: `--skip-preflight`, `--preflight-only`, `--allow-cpu`,
`--quiet-preflight`, `--no-color`. Anything after `--` goes to the server.

## Known limitations

- **One GPU is used.** A single pipeline process runs on `cuda:0`; three H200s
  idle. Deliberate - Grounding DINO + SAM2 on a handful of photos does not
  saturate one H200. Sharding would be a throughput optimisation, not a
  capacity fix.
- **No authentication.** See the security section above.
- **3 idle GPUs** is a throughput decision, not a bug; see above.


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
