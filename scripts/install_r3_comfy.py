"""Install the pinned, free R3 local model into this checkout's ignored .local.

Windows/NVIDIA reference environment. No cloud API, account token or paid
service is used. Weights/venv are intentionally excluded from Git/releases.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMIT = "892d255e7ad412fb318edad0a06b4e7b667f9ccc"
MODEL_REVISION = "9cfd069101959ca3828bf9c04a4419870832b74f"
MODEL_FILE = "v1-5-pruned-emaonly-fp16.safetensors"
MODEL_SHA256 = "e9476a13728cd75d8279f6ec8bad753a66a1957ca375a1464dc63b37db6e3916"
MODEL_URL = f"https://huggingface.co/Comfy-Org/stable-diffusion-1.5/resolve/{MODEL_REVISION}/{MODEL_FILE}"


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1024 * 1024):
            value.update(chunk)
    return value.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python 3.12 interpreter for the model venv",
    )
    args = parser.parse_args()
    local = ROOT / ".local"
    tool = local / "tools/ComfyUI"
    python = local / "comfy-venv/Scripts/python.exe"
    model = tool / "models/checkpoints" / MODEL_FILE
    if args.verify_only:
        if not tool.is_dir() or not python.is_file() or not model.is_file():
            raise RuntimeError("Model environment is incomplete; install it first.")
    else:
        if os.name != "nt":
            raise RuntimeError(
                "The pinned dependency lock is for the tested Windows/NVIDIA environment. See docs/r3/RUNBOOK.md for other platforms."
            )
        local.mkdir(exist_ok=True)
        if not tool.exists():
            subprocess.run(
                ["git", "clone", "https://github.com/Comfy-Org/ComfyUI.git", str(tool)],
                check=True,
            )
            subprocess.run(
                ["git", "checkout", "--detach", COMMIT], cwd=tool, check=True
            )
        if not python.exists():
            subprocess.run(
                [args.python, "-m", "venv", str(local / "comfy-venv")], check=True
            )
        subprocess.run(
            [
                str(python),
                "-m",
                "pip",
                "install",
                "--isolated",
                "--index-url",
                "https://pypi.org/simple",
                "--extra-index-url",
                "https://download.pytorch.org/whl/cu128",
                "-r",
                str(ROOT / "infra/models/r3-comfy-windows.lock"),
            ],
            check=True,
        )
        model.parent.mkdir(parents=True, exist_ok=True)
        if not model.exists():
            temporary = model.with_suffix(".download")
            with (
                urllib.request.urlopen(MODEL_URL, timeout=45) as response,
                temporary.open("wb") as output,
            ):
                while chunk := response.read(1024 * 1024):
                    output.write(chunk)
            if digest(temporary) != MODEL_SHA256:
                raise RuntimeError(
                    "Downloaded model checksum differs; no model was activated."
                )
            temporary.replace(model)
    actual = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=tool, text=True
    ).strip()
    if actual != COMMIT or digest(model) != MODEL_SHA256:
        raise RuntimeError(
            "Code/model version differs from the accepted R3 reference; existing files were preserved."
        )
    subprocess.run(
        [
            str(python),
            "-c",
            "import torch; assert torch.cuda.is_available(); print('CUDA:',torch.cuda.get_device_name(0))",
        ],
        check=True,
    )
    record = {
        "comfyui_commit": COMMIT,
        "model_revision": MODEL_REVISION,
        "model_filename": MODEL_FILE,
        "model_sha256": MODEL_SHA256,
        "model_license": "creativeml-openrail-m",
        "model_url": MODEL_URL,
    }
    (local / "model-install.json").write_text(
        json.dumps(record, indent=2), encoding="utf-8"
    )
    print("R3 fixed code/model checksums and actual CUDA readiness passed.")


if __name__ == "__main__":
    main()
