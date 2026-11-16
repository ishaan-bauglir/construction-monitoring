#!/usr/bin/env python3
"""Site Progress - Comprehensive Playwright E2E Test Suite Runner.

Usage:
    python tests/run_tests.py
    python tests/run_tests.py --headed
    python tests/run_tests.py --headed --slowmo 1000
    python tests/run_tests.py -k test_geomap
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE_URL = "https://localhost:8000/ui/"
HEALTH_URL = "https://localhost:8000/api/health"


def is_server_running() -> bool:
    import ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    try:
        req = urllib.request.Request(HEALTH_URL)
        with urllib.request.urlopen(req, context=ctx, timeout=3) as resp:
            return resp.status == 200
    except Exception:
        return False


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Playwright End-to-End Test Suite")
    parser.add_argument("--headed", action="store_true", help="Launch real visible browser window on screen")
    parser.add_argument("--slowmo", type=int, default=0, help="Slow down actions by N milliseconds (default 700ms when headed)")
    parser.add_argument("-k", "--filter", type=str, default="", help="Filter tests by keyword expression")
    parser.add_argument("--module", type=str, default="", help="Run a specific test module (e.g. test_01)")
    args = parser.parse_args()

    print("\n" + "=" * 65)
    print("   CONSTRUCTION MONITORING - PLAYWRIGHT E2E TEST SUITE")
    print("=" * 65)

    # 1. Health check
    print(f"\n[1/3] Checking server health at {BASE_URL}...")
    if not is_server_running():
        print("[-] Server is not currently running. Please launch 'python run.py' first.")
        return 1
    print("[+] Server is online and healthy!")

    # 2. Locate pytest
    venv_pytest = ROOT / ".venv" / "Scripts" / "pytest.exe"
    pytest_bin = str(venv_pytest) if venv_pytest.is_file() else "pytest"

    # 3. Assemble command & environment
    env = dict(os.environ)
    cmd = [
        pytest_bin,
        str(ROOT / "tests"),
        "-v",
        "--tb=short"
    ]

    if args.headed:
        cmd.append("--headed")
        env["HEADED"] = "1"
        slow = args.slowmo if args.slowmo > 0 else 700
        cmd.extend(["--slowmo", str(slow)])
        env["SLOWMO"] = str(slow)
        print(f"[*] Visual Headed Mode enabled: Chrome will open on screen with {slow}ms slow motion.")

    if args.filter:
        cmd.extend(["-k", args.filter])

    if args.module:
        target = ROOT / "tests" / f"{args.module}.py" if not args.module.endswith(".py") else ROOT / "tests" / args.module
        if target.is_file():
            cmd[1] = str(target)

    print(f"\n[2/3] Executing test suite: {' '.join(cmd)}\n")
    start = time.time()
    res = subprocess.run(cmd, cwd=str(ROOT), env=env)
    elapsed = time.time() - start

    print("\n" + "=" * 65)
    print(f"[3/3] Execution completed in {elapsed:.2f}s (Exit code: {res.returncode})")
    print("=" * 65 + "\n")
    return res.returncode


if __name__ == "__main__":
    sys.exit(main())
