"""R2 private profile and owned processes. R1/R0 services remain untouched."""

import subprocess
import sys

import r0_runtime as runtime

runtime.STATE = runtime.LOCAL / "r2-processes.json"
runtime.LOGS = runtime.LOCAL / "r2-logs"
runtime.PROFILE_LABEL = "R2"


def initialize() -> dict[str, str]:
    if not (runtime.LOCAL / "api.env").exists():
        subprocess.run([sys.executable, str(runtime.ROOT / "scripts/local_setup.py"),
                        "--api-port", "8050", "--web-port", "5218"],
                       cwd=runtime.ROOT, check=True, creationflags=runtime.NO_WINDOW)
    return runtime.read_profile()


runtime.initialize = initialize

if __name__ == "__main__":
    runtime.main()
