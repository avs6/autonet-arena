"""Compatibility CLI for the network domain."""

import subprocess
from anl4.network.lab import *  # noqa: F403
from anl4.network.lab import main

if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, subprocess.TimeoutExpired) as error:
        raise SystemExit(str(error)) from error
