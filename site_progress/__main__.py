"""Launcher: preflight, then serve. Run with `python -m site_progress`.

The server now runs the preflight itself, in every start path (this launcher,
`python tools/app_server.py`, and the systemd unit), so this wrapper only adds
argument handling and a banner. It does NOT probe a second time - the server
owns that, and running it twice would double the startup cost and print the
report twice.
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
    "--no-color", "--color", "--ssl", "--https", "--no-ssl", "--http", "--plain-http", "--cert", "--key",
}


def _banner() -> None:
    from site_progress import __version__

    print(f"\033[1mSite Progress {__version__}\033[0m"
          f"  \033[90m{ROOT}\033[0m")


def run_preflight(allow_cpu: bool, quiet: bool) -> tuple[bool, str]:
    """Deprecated shim: kept so older callers do not break.

    The server itself now runs the probe in _startup_preflight(), so this is
    no longer called by main(). It is retained only as a programmatic helper.
    """
    import preflight

    rep = preflight.Reporter(
        quiet=quiet, force_color=True if not quiet else None)
    if not quiet:
        print(rep.c("\npreflight", "1")
              + rep.c("  -  live probes for this machine", "90"))
    _code, report = preflight.run(rep)
    return (report["ready"] or allow_cpu), report["mode"]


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
        description="Start the Site Progress server (runs preflight first).",
        epilog="The server performs the preflight probes itself, so this "
               "wrapper only adds argument handling. Anything after -- is "
               "passed to tools/app_server.py verbatim.")
    ap.add_argument("--skip-preflight", action="store_true",
                    help="start without probing first")
    ap.add_argument("--preflight-only", action="store_true",
                    help="run the probes and exit without starting the server")
    ap.add_argument("--allow-cpu", action="store_true",
                    help="do not treat a missing/unusable GPU as a blocker")
    ap.add_argument("--quiet-preflight", action="store_true",
                    help="probe quietly; only warnings/errors are shown")
    ap.add_argument("--no-color", action="store_true", help="disable colour")
    ap.add_argument("--no-ssl", "--http", action="store_true", dest="no_ssl",
                    help="disable HTTPS and run plain HTTP (default is HTTPS enabled)")
    ap.add_argument("--ssl", "--https", action="store_true", dest="ssl",
                    help="explicitly enable HTTPS / SSL (active by default)")
    ap.add_argument("--cert", help="path to custom SSL certificate (.pem / .crt)")
    ap.add_argument("--key", help="path to custom SSL private key (.pem / .key)")
    args = ap.parse_args(argv)

    if args.no_color:
        os.environ["NO_COLOR"] = "1"

    _banner()

    if args.preflight_only:
        import preflight

        rep = preflight.Reporter(quiet=args.quiet_preflight)
        if not args.quiet_preflight:
            print(rep.c("\npreflight", "1")
                  + rep.c("  -  live probes for this machine", "90"))
        code, report = preflight.run(rep)
        return 0 if report["ready"] else 1

    # Hand the probe flags to the server, which runs the probes itself. This
    # keeps ONE report per start regardless of how the server was launched.
    server_args = list(passthrough)
    if args.skip_preflight:
        server_args.append("--skip-preflight")
    if args.allow_cpu:
        server_args.append("--allow-cpu")
    if args.quiet_preflight:
        server_args.append("--quiet-preflight")
    if args.no_ssl:
        server_args.append("--no-ssl")
    elif args.ssl:
        server_args.append("--ssl")
    if args.cert:
        server_args.extend(["--cert", args.cert])
    if args.key:
        server_args.extend(["--key", args.key])

    server = load_server()
    # app_server.main() reads sys.argv directly.
    sys.argv = ["app_server.py"] + server_args
    return server.main()


if __name__ == "__main__":
    raise SystemExit(main())
