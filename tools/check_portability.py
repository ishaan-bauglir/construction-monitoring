"""Portability linter: enforce the single-source promise.

The Windows laptop and the Red Hat GPU server run the SAME Python files. That
only stays true if no module reaches for a platform-specific detail inline.
This linter fails the build when one does.

Forbidden inline (must go through scripts/runtime_env.py instead):
  * hardcoded venv paths      .venv\\Scripts\\python.exe, .venv/bin/python
  * hardcoded compute device  --device cpu / "cuda" / device="cpu"
  * hardcoded thread budgets  --threads 8
  * Windows-only imports      winreg, msvcrt
  * hardcoded connection paths LOCALAPPDATA / /etc/...
  * platform probes           sys.platform == "win32", os.name == "nt"

Exempt: scripts/runtime_env.py itself (it is the shim), plus the throwaway
probe/ and patch_*/re2/ scratch trees, which are not shipped.

Run:
    python tools/check_portability.py
    python tools/check_portability.py --json
Exit code 1 if any finding is an error.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHIM = "scripts/runtime_env.py"

#: Directories that are scratch/debug material and never shipped.
SKIP_DIRS = {".git", ".venv", "dist", "build", "node_modules",
             "__pycache__", "eval", "re2", "re", "sample_images",
             "projects", "outputs", "uploads", "queries", "ui"}
SKIP_FILES = {"check_portability.py"}

# (rule id, compiled regex, message, severity)
RULES: list[tuple[str, re.Pattern, str, str]] = [
    ("venv-path",
     re.compile(r"""["']\.venv[\\/]""", re.I),
     "hardcoded .venv path - use runtime_env.python_exe()", "error"),
    ("venv-scripts",
     re.compile(r"""["'][^"']*\\Scripts\\[Pp]ython\.exe"""),
     "hardcoded Windows venv interpreter - use runtime_env.venv_python()", "error"),
    ("device-flag",
     re.compile(r"""["']--device["']\s*,\s*["'](cpu|cuda|mps)["']"""),
     "hardcoded --device value - use runtime_env.pipeline_device_args()", "error"),
    ("device-kwarg",
     # only a keyword ARGUMENT (after "(" or ","), so a local variable
     # assignment like `device = "cpu"` inside a fallback branch is not a hit
     re.compile(r"""[(,]\s*device\s*=\s*["'](cpu|cuda)["']"""),
     "hardcoded device= kwarg - use runtime_env.device()", "error"),
    ("thread-flag",
     re.compile(r"""["']--threads["']\s*,\s*["']\d+["']"""),
     "hardcoded --threads value - use runtime_env.threads()", "error"),
    ("win-only-import",
     re.compile(r"^\s*import\s+(winreg|msvcrt)\b|^\s*from\s+(winreg|msvcrt)\b",
                re.M),
     "Windows-only import - guard it with runtime_env.IS_WINDOWS", "error"),
    ("localappdata",
     re.compile(r"""os\.environ(?:\.get)?[\[(]?\s*["']LOCALAPPDATA"""),
     "LOCALAPPDATA is Windows-only - use runtime_env.default_pg_conn_file()",
     "error"),
    ("platform-branch",
     re.compile(r"""\bsys\.platform\s*==\s*["']win32["']|\bos\.name\s*==\s*["']nt["']"""),
     "inline platform branch - use runtime_env.IS_WINDOWS / IS_LINUX", "warn"),
    # An alpha/dev version pinned in a requirements file is almost always a
    # guess: those tags are not covered by compatibility guarantees and often
    # are not published for every platform. See requirements/windows-arm64.txt
    # for why the two platforms cannot share a version.
    ("unstable-pin",
     re.compile(r"""^\s*(torch|torchvision|numpy)\S*==[^\s#]*[.][0-9a-z]+(a|b|rc|dev)""",
                re.M | re.I),
     "pinned an alpha/rc/dev build - pin a stable release", "error"),
]

#: A usage example in a docstring is executable text an operator will paste
#: verbatim. A file that shows ONLY the Windows venv form is a real trap on a
#: Linux box, so the check is per-FILE: Windows mentioned, Linux never.
_WIN_VENV = re.compile(r"\.venv[\\/]Scripts[\\/]")
_LINUX_VENV = re.compile(r"\.venv[\\/]bin[\\/]")

#: config/runtime.json ships to BOTH platforms, so any value here overrides the
#: platform default on the machine it did not mean for. A hardcoded
#: "device": "cpu" silently forces CPU on the CUDA server. Only _-prefixed
#: documentation keys may carry literal values.
_RUNTIME_JSON = "config/runtime.json"
_RUNTIME_KEYS = {"device", "threads", "venv_dir", "pg_conn_file", "ollama_host"}

#: Comment lines legitimately mention the platforms they support.
_STRIP = re.compile(r"^\s*#.*$")

def iter_sources() -> list[Path]:
    """Shipped .py files, pruning skipped directories DURING the walk.

    rglob("*.py") descends into .venv (650 MB), eval/runs, models/ and
    sample_images before any filtering happens. On a local NTFS drive that is
    merely wasteful; run from a WSL /mnt/c mount (9p, every stat is a
    round-trip) it takes minutes and appears to hang. Prune in os.walk so the
    skipped trees are never entered.
    """
    out: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        here = Path(dirpath)
        rel = here.relative_to(ROOT)
        # Prune in place - this is what os.walk honours.
        dirnames[:] = [d for d in dirnames
                       if not (rel == Path(".") and d in SKIP_DIRS)]
        for name in filenames:
            if not name.endswith(".py") or name in SKIP_FILES:
                continue
            p = here / name
            relp = p.relative_to(ROOT)
            if relp.parts and relp.parts[0] in SKIP_DIRS:
                continue
            if str(relp).replace("\\", "/") == SHIM:
                continue  # the shim is allowed to know about platforms
            out.append(p)
    return sorted(out)


def scan(path: Path) -> list[dict]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return [{"file": _rel(path), "line": 0,
                 "rule": "unreadable", "severity": "error",
                 "message": str(exc)}]
    findings: list[dict] = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = _STRIP.sub("", raw)
        if not line.strip():
            continue
        for rid, rx, msg, sev in RULES:
            if rx.search(line):
                findings.append({
                    "file": _rel(path), "line": n, "rule": rid,
                    "severity": sev, "message": msg,
                    "code": raw.strip()[:120],
                })
    return findings


def _rel(p: Path) -> str:
    return str(p.relative_to(ROOT)).replace("\\", "/")


def check_syntax(paths: list[Path]) -> list[dict]:
    """Every shipped module must at least parse on this interpreter."""
    out: list[dict] = []
    for p in paths:
        try:
            ast.parse(p.read_text(encoding="utf-8-sig"), filename=str(p))
        except SyntaxError as exc:
            out.append({"file": _rel(p), "line": exc.lineno or 0,
                        "rule": "syntax", "severity": "error",
                        "message": f"SyntaxError: {exc.msg}"})
        except OSError as exc:
            out.append({"file": _rel(p), "line": 0, "rule": "unreadable",
                        "severity": "error", "message": str(exc)})
    return out


def check_shim_usable() -> list[dict]:
    """The shim itself must import cleanly and answer its questions."""
    out: list[dict] = []
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import runtime_env as RT
    except Exception as exc:  # noqa: BLE001
        return [{"file": SHIM, "line": 0, "rule": "shim-import",
                 "severity": "error",
                 "message": f"{type(exc).__name__}: {exc}"}]
    try:
        info = RT.describe()
    except Exception as exc:  # noqa: BLE001
        return [{"file": SHIM, "line": 0, "rule": "shim-describe",
                 "severity": "error",
                 "message": f"{type(exc).__name__}: {exc}"}]
    if info["device"] not in ("cpu", "cuda", "auto"):
        out.append({"file": SHIM, "line": 0, "rule": "shim-device",
                    "severity": "error",
                    "message": f"device must be cpu|cuda, got {info['device']!r}"})
    if not info["python"]:
        out.append({"file": SHIM, "line": 0, "rule": "shim-python",
                    "severity": "error", "message": "no interpreter resolved"})
    return out


def check_docs(paths: list[Path]) -> list[dict]:
    """Per-file docstring check: Windows-only usage examples are a Linux trap.

    A usage line in a docstring is text an operator pastes verbatim. If a file
    only ever shows `.venv\\Scripts\\python.exe`, a Linux reader has no way to
    know there is a different form - the command simply fails.
    """
    out: list[dict] = []
    for p in paths:
        try:
            text = p.read_text(encoding="utf-8-sig")
        except OSError:
            continue
        if _WIN_VENV.search(text) and not _LINUX_VENV.search(text):
            out.append({
                "file": _rel(p), "line": 0, "rule": "windows-only-doc",
                "severity": "error",
                "message": ("usage example only shows the Windows venv path; "
                            "add the Linux form (.venv/bin/python) so the "
                            "command is usable on the server"),
            })
    return out


def check_runtime_config() -> list[dict]:
    """config/runtime.json must not pin values that differ per platform.

    Found in the field: shipping "device": "cpu" in a file both platforms read
    meant the Linux server silently ran on CPU. Null/absent is the only correct
    value here; per-machine overrides go in the environment or a
    CM_RUNTIME_CONFIG file.
    """
    path = ROOT / _RUNTIME_JSON
    if not path.is_file():
        return []
    out: list[dict] = []
    try:
        doc = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return [{"file": _RUNTIME_JSON, "line": 0, "rule": "runtime-json",
                 "severity": "error", "message": f"unreadable: {exc}"}]
    if not isinstance(doc, dict):
        return [{"file": _RUNTIME_JSON, "line": 0, "rule": "runtime-json",
                 "severity": "error", "message": "expected a JSON object"}]
    for key in _RUNTIME_KEYS & set(doc):
        if doc[key] is not None:
            out.append({
                "file": _RUNTIME_JSON, "line": 0, "rule": "runtime-json-pin",
                "severity": "error",
                "message": (f'"{key}": {doc[key]!r} is hardcoded, but this file is '
                            "read on every platform - it will override the "
                            "platform default on the machine it did not mean "
                            "for. Use null, or set it per machine via "
                            "CM_* env vars / CM_RUNTIME_CONFIG."),
            })
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    args = ap.parse_args()

    srcs = iter_sources()
    findings = (check_syntax(srcs) + check_shim_usable()
                + check_runtime_config() + check_docs(srcs))
    for p in srcs:
        findings += scan(p)

    errors = [f for f in findings if f["severity"] == "error"]
    warns = [f for f in findings if f["severity"] == "warn"]

    if args.json:
        print(json.dumps({"files_scanned": len(srcs),
                          "errors": len(errors), "warnings": len(warns),
                          "findings": findings}, indent=2))
        return 1 if errors else 0

    for f in findings:
        print(f"  {f['severity'].upper():5} {f['file']}:{f['line']}  "
              f"[{f['rule']}] {f['message']}")
        if f.get("code"):
            print(f"        {f['code']}")
    print(f"\nPORTABILITY: {len(srcs)} file(s) scanned, "
          f"{len(errors)} error(s), {len(warns)} warning(s)")
    if errors:
        print("Move every platform-specific detail behind "
              "scripts/runtime_env.py.")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
