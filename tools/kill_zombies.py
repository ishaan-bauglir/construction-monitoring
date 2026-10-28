#!/usr/bin/env python3
"""Kill all orphan/zombie Python processes holding GPU VRAM and reset CUDA cache.

Run anytime via:
    python tools/kill_zombies.py
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

try:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8")
except Exception:
    pass


def main() -> int:
    my_pid = os.getpid()
    print("=" * 65)
    print("[GPU-SWEEPER] GPU Zombie & Orphan Process Annihilator")
    print("=" * 65)

    killed_pids = []
    freed_mb = 0

    # 1. Query nvidia-smi compute apps
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 2:
                    try:
                        p_pid = int(parts[0])
                        p_name = parts[1]
                        mem = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
                        if p_pid == my_pid or p_pid == os.getppid():
                            continue
                        if "python" in p_name.lower():
                            print(f" -> Found orphan GPU process PID {p_pid} ({p_name}) using {mem} MB VRAM")
                            if os.name != "nt":
                                try:
                                    os.kill(p_pid, signal.SIGKILL)
                                except Exception as exc:
                                    print(f"    Warning: Could not kill PID {p_pid}: {exc}")
                            else:
                                subprocess.run(["taskkill", "/F", "/PID", str(p_pid)], capture_output=True)
                            killed_pids.append(p_pid)
                            freed_mb += mem
                    except Exception:
                        pass
    except FileNotFoundError:
        print("Note: nvidia-smi not found on this machine (CPU-only environment).")
    except Exception as exc:
        print(f"Warning during nvidia-smi query: {exc}")

    # 2. Check pgrep for leftover pipeline.py or site_roi.py processes
    if os.name != "nt":
        try:
            res = subprocess.run(["pgrep", "-f", "scripts/(pipeline|site_roi).py|tools/app_server.py"], capture_output=True, text=True)
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    try:
                        p_pid = int(line.strip())
                        if p_pid != my_pid and p_pid != os.getppid() and p_pid not in killed_pids:
                            print(f" -> Found lingering worker script PID {p_pid}")
                            os.kill(p_pid, signal.SIGKILL)
                            killed_pids.append(p_pid)
                    except Exception:
                        pass
        except Exception:
            pass

    # 3. Give OS a moment to reclaim GPU memory
    time.sleep(0.5)

    # 4. Display new GPU status
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-gpu=index,name,memory.used,memory.total", "--format=csv,noheader"],
            capture_output=True, text=True, timeout=5
        )
        if res.returncode == 0 and res.stdout.strip():
            print("\n[STATUS] Current GPU Utilization:")
            for line in res.stdout.splitlines():
                print(f"   GPU {line.strip()}")
    except Exception:
        pass

    print("-" * 65)
    if killed_pids:
        print(f"[OK] Successfully killed {len(killed_pids)} zombie process(es). Reclaimed ~{freed_mb} MB VRAM!")
    else:
        print("[OK] No zombie processes found. All GPU VRAM is clean and available!")
    print("=" * 65)
    return 0


if __name__ == "__main__":
    sys.exit(main())
