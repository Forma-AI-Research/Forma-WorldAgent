#!/usr/bin/env bash
# Set up native libraries, local configuration, and Cycles in the active environment.
set -euo pipefail
if [[ $# -gt 1 || ( $# -eq 1 && "$1" != --render-only ) ]]; then
  echo "usage: bash tools/bootstrap.sh [--render-only]" >&2
  exit 2
fi
cd "$(dirname "$0")/.."
umask 077
unset PYTHONHOME PYTHONPATH
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
if [[ -z "${CONDA_PREFIX:-}" || ! -x "$CONDA_PREFIX/bin/python" ]]; then
  echo "Activate the project Conda environment first." >&2
  exit 1
fi
python - <<'PY'
import os, json, sys
from pathlib import Path
if sys.version_info[:2] != (3, 13) or Path(sys.prefix).resolve() != Path(os.environ["CONDA_PREFIX"]).resolve():
    raise SystemExit("Activate the Python 3.13 Conda environment first.")
for p in Path('runs').glob('*/process.json'):
    pid=json.loads(p.read_text())['pid']
    if not (p.parent/'result.json').exists() and Path('/proc',str(pid)).exists():
        raise SystemExit('An agent process is active. Environment is unchanged.')
PY

mkdir -p .runtime/{tmp,cache,lib,debs,logs,queue,isaac_sim} samples runs
cat >.runtime/env <<'ENV'
export TMPDIR="$PWD/.runtime/tmp" PIP_CACHE_DIR="$PWD/.runtime/cache"
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OMP_NUM_THREADS=4 OPENBLAS_NUM_THREADS=1
export PYTHONPATH="$PWD/src"
export LD_LIBRARY_PATH="$PWD/.runtime/lib/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
ENV
source .runtime/env
if ! test -x .runtime/lib/usr/bin/bwrap; then
  (cd .runtime/debs && apt-get download libxkbcommon0 libvulkan1 bubblewrap)
  for d in .runtime/debs/*.deb; do dpkg-deb -x "$d" .runtime/lib; done
fi

# Only the controller needs a private configuration file.
python - "$@" <<'PY'
import shutil, subprocess, sys
from pathlib import Path
from forma.settings import RENDER_VARS, load_env, render_settings

worker = "--render-only" in sys.argv
if not worker:
    env = Path(".env")
    if env.is_symlink() or (env.exists() and not env.is_file()):
        raise SystemExit("Expected .env to be a regular file.")
    if not env.exists():
        with env.open("x", encoding="utf-8") as stream:  # umask 077 gives mode 600
            stream.write("""# Use literal values without quotes or shell expansions.
# Model provider. Set exactly one of FORMA_API_KEY_FILE and FORMA_API_KEY.
FORMA_API_BASE=https://api.openai.com/v1
FORMA_API_AUTH=bearer
FORMA_MODEL=
FORMA_RESPONSE_MODEL=
FORMA_API_KEY_FILE=
FORMA_API_KEY=

# Single-host Linux. Use the standalone Isaac Sim python.sh absolute path.
FORMA_ISAAC_PYTHON=
FORMA_GPU_INDEX=0
FORMA_RENDER_DEVICE=cuda
FORMA_MIN_FREE_MIB=4096
# Leave blank to use FORMA_GPU_INDEX.
FORMA_ISAAC_GPU=

# Optional SSH aliases. An empty host selects local execution.
FORMA_RENDER_HOST=
FORMA_RENDER_ROOT=
FORMA_ISAAC_HOSTS=
FORMA_ISAAC_IMAGE=
""")
        print("Created .env. Edit it before inference.", flush=True)
    else:
        print("Using existing .env without changes.", flush=True)
    load_env(RENDER_VARS)

cfg = render_settings()
if (worker or cfg["backend"] == "local") and cfg["device"] != "cpu":
    if shutil.which("nvidia-smi"):
        subprocess.run([sys.executable, "tools/prepare_cuda.py", "--index", str(cfg["gpu"])], check=True)
    elif cfg["device"] == "cuda":
        raise SystemExit("CUDA rendering requires nvidia-smi. Check the NVIDIA driver.")
PY

python -m pip check
python -B -c 'import bpy; print("Blender", bpy.app.version_string)'
# SSH workers can use the same interpreter without activating a login shell.
ln -sfnT "$CONDA_PREFIX/bin/python" .runtime/python
if [[ "${1:-}" == --render-only ]]; then
  exit 0
fi
g++ -std=c++17 -O3 -shared -fPIC src/forma/sat.cpp -o .runtime/sat.so.next
mv .runtime/sat.so.next .runtime/sat.so
g++ -std=c++17 -O3 -shared -fPIC src/forma/project.cpp -o .runtime/project.so.next
mv .runtime/project.so.next .runtime/project.so
python -m pytest -q -p no:cacheprovider tests/test_workflow.py tests/test_focus.py
python -B tools/check_release.py --record-build
