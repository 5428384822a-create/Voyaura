"""Run R1 in its own profile and ports; preserve the accepted R0 instance."""

import subprocess
import sys

import r0_runtime as runtime

runtime.STATE = runtime.LOCAL / "r1-processes.json"
runtime.LOGS = runtime.LOCAL / "r1-logs"
runtime.PROFILE_LABEL = "R1"


def initialize() -> dict[str, str]:
    if not (runtime.LOCAL / "api.env").exists():
        subprocess.run(
            [
                sys.executable,
                str(runtime.ROOT / "scripts/local_setup.py"),
                "--api-port",
                "8040",
                "--web-port",
                "5208",
            ],
            cwd=runtime.ROOT,
            check=True,
            creationflags=runtime.NO_WINDOW,
        )
    return runtime.read_profile()


runtime.initialize = initialize

if __name__ == "__main__":
    runtime.main()
