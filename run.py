#!/usr/bin/env python3
"""Site Progress - 1-command server launcher.

Usage:
    python run.py
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def main() -> int:
    # Auto-delegate to .venv python if invoked via system Python
    venv_py_win = ROOT / ".venv" / "Scripts" / "python.exe"
    venv_py_nix = ROOT / ".venv" / "bin" / "python"
    venv_py = venv_py_win if sys.platform == "win32" else venv_py_nix

    if venv_py.is_file() and Path(sys.executable).resolve() != venv_py.resolve():
        target_script = str(ROOT / "tools" / "app_server.py")
        os.execv(str(venv_py), [str(venv_py), "-u", target_script, *sys.argv[1:]])

    # Already in venv or no venv present: run directly
    for d in ("scripts", "tools"):
        p = str(ROOT / d)
        if p not in sys.path:
            sys.path.insert(0, p)

    import app_server
    return app_server.main()


if __name__ == "__main__":
    raise SystemExit(main())
