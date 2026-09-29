"""Site Progress - single entry point for both platforms.

    python -m site_progress

Runs the preflight probes first, so the console shows exactly what was found
on this machine, then starts the server in the same process. If a probe finds a
real blocker the app does not start and the reason is on screen - the point is
to find out before a job fails on a GPU server, not after.

    python -m site_progress --skip-preflight      # just start
    python -m site_progress --allow-cpu           # CPU is acceptable here
    python -m site_progress --port 8080           # anything else is passed
    python -m site_progress --preflight-only      # check and exit
    python -m site_progress -- --port 9000        # explicit passthrough
"""

__version__ = "1.0.0"

__all__ = ["__version__"]
