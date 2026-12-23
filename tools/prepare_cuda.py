"""Add a Cycles kernel only when the bpy wheel lacks one for the selected GPU."""

import argparse
from pathlib import Path
import re
import os
import shutil
import sysconfig
import subprocess
import tempfile

import zstandard


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=int, default=int(os.getenv("FORMA_GPU_INDEX", "0")))
    args = parser.parse_args()
    capability = subprocess.check_output([
        "nvidia-smi", "-i", str(args.index), "--query-gpu=compute_cap",
        "--format=csv,noheader,nounits"], text=True).strip()
    if not re.fullmatch(r"\d+\.\d", capability):
        raise ValueError("Could not determine CUDA compute capability")
    arch = "sm_" + capability.replace(".", "")
    folder = next(Path(sysconfig.get_path("platlib")).glob("bpy/*/scripts/addons_core/cycles/lib"), None)
    if folder is None:
        raise SystemExit("Install requirements.txt in the active Conda environment first.")
    target = folder / f"kernel_{arch}.cubin.zst"
    if target.is_file():
        print("Cycles kernel installed for", arch)
        return
    ptxas = shutil.which("ptxas") or "/usr/local/cuda/bin/ptxas"
    source = folder / "kernel_compute_75.ptx.zst"
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        p = Path(tmp)
        with source.open("rb") as f, (p / "in.ptx").open("wb") as out:
            zstandard.ZstdDecompressor().copy_stream(f, out)
        subprocess.run([ptxas, "-arch=" + arch, "in.ptx", "-o", "kernel.cubin"], cwd=p, check=True)
        data = (p / "kernel.cubin").read_bytes()
        if not data.startswith(b"\x7fELF"):
            raise RuntimeError("Invalid CUDA binary")
        built = p / target.name
        built.write_bytes(zstandard.ZstdCompressor(level=4).compress(data))
        built.replace(target)
    print("Built Cycles kernel for", arch)


if __name__ == "__main__":
    main()
