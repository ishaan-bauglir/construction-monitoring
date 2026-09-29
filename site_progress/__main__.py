"""Launcher: preflight, then serve. Run with `python -m site_progress`.

The two stages share one process on purpose. The preflight already imported the
runtime shim and probed torch; importing the server afterwards reuses that, so
there is no second interpreter start-up and the device decision the user was
just shown is the one the server actually uses.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for _d in ("scripts", "tools"):
    p = str(ROOT / _d)
    if p not in sys.path:
        sys.path.insert(0, p)

# Console output must survive a C-locale systemd unit and a legacy Windows
# code page: a non-ASCII note must never raise UnicodeEncodeError.
import runtime_env as RT  # noqa: E402

# CPython block-buffers stdout when it is not a TTY. The whole point of this
# launcher is progressive output, and it is routinely piped, redirected to a
# log, or captured by journalctl - so line buffering is required, not cosmetic.
# Without it `python -m site_progress | tee run.log` shows nothing at all until
# the process exits, which looks exactly like a hang.
for _s in (sys.stdout, sys.stderr):
    try:
        if _s is not None and hasattr(_s, "reconfigure"):
            _s.reconfigure(line_buffering=True)
    except (ValueError, OSError):
        pass

#: Everything the launcher understands; the rest is forwarded to the server.
OWN_FLAGS = {
    "--skip-preflight", "--preflight-only", "--allow-cpu",
    "--no-color", "--color",
}


def _banner() -> None:
    from site_progress import __version__

    print(f"\033[1mSite Progress {__version__}\033[0m"
          f"  \033[90m{ROOT}\033[0m")


def run_preflight(allow_cpu: bool, quiet: bool) -> tuple[bool, str]:
    """Run the probe suite live, then return (ok, mode).

    Uses preflight's programmatic API rather than scraping its stdout, so the
    device decision the launcher acts on is exactly the one the user was shown.
    """
    import preflight

    rep = preflight.Reporter(
        quiet=quiet, force_color=True if not quiet else None)
    if not quiet:
        print(rep.c("\npreflight", "1")
              + rep.c("  -  live probes for this machine", "90"))
    code, report = preflight.run(rep)
    mode = report["mode"]

    if not quiet:
        print()
    if not report["ready"] and not allow_cpu:
        print(rep.c("  Preflight found blockers, so the server was not started.",
                    "1;31"))
        print(rep.c("  Fix the errors above, or re-run with --allow-cpu to start "
                    "anyway.", "90"))
    return (report["ready"] or allow_cpu), mode


def load_server():
    """Import tools/app_server.py as a module without executing its main()."""
    path = ROOT / "tools" / "app_server.py"
    if not path.is_file():
        raise FileNotFoundError(f"{path} not found")
    spec = importlib.util.spec_from_file_location("site_progress_server", path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    # Split "--" passthrough, and peel off the flags the launcher owns.
    passthrough: list[str] = []
    if "--" in argv:
        i = argv.index("--")
        passthrough = argv[i + 1:]
        argv = argv[:i]

    ap = argparse.ArgumentParser(
        prog="python -m site_progress",
        description="Run preflight, then start the Site Progress server.",
        epilog="Anything after -- is passed to tools/app_server.py verbatim.")
    ap.add_argument("--skip-preflight", action="store_true",
                    help="start without probing first")
    ap.add_argument("--preflight-only", action="store_true",
                    help="run the probes and exit without starting the server")
    ap.add_argument("--allow-cpu", action="store_true",
                    help="do not treat a missing/unusable GPU as a blocker")
    ap.add_argument("--quiet-preflight", action="store_true",
                    help="probe quietly; only the summary is shown")
    ap.add_argument("--no-color", action="store_true", help="disable colour")
    args = ap.parse_args(argv)

    if args.no_color:
        os.environ["NO_COLOR"] = "1"

    if not args.skip_preflight:
        _banner()
        ok, mode = run_preflight(allow_cpu=args.allow_cpu,
                                 quiet=args.quiet_preflight)
        if not ok:
            return 1
        if args.preflight_only:
            return 0
        print()
        print(f"  \033[1mstarting server\033[0m  \033[90m(mode: {mode})\033[0m",
              flush=True)
        print()
    elif args.preflight_only:
        return 0

    server = load_server()
    # app_server.main() reads sys.argv directly.
    sys.argv = ["app_server.py"] + passthrough
    return server.main()


if __name__ == "__main__":
    raise SystemExit(main())
