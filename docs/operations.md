# Distributed setup

Follow the [setup guide](../README.md) on the controller. Rendering and simulation run locally unless you configure a remote worker. Use SSH aliases with verified host keys and noninteractive login. Keep model credentials on the controller.

## Simulation dispatcher

The launch script checks the dispatcher before submitting each job. A healthy dispatcher can accept more jobs while busy. To check its status or stop it after the last job, run the following commands separately.

```bash
.runtime/python isaac_sim/control.py status
.runtime/python isaac_sim/control.py stop
```

If startup fails, check the Isaac Sim settings in `.env` and the log at `.runtime/isaac_sim/dispatcher.log`.

## Remote rendering

Install Conda on the Linux GPU host. From the project root, install the dependencies and set up the render worker.

```bash
conda create -y -n forma-worldagent python=3.13 pip
conda activate forma-worldagent
python -m pip install -r requirements.txt
bash tools/bootstrap.sh --render-only
```

The worker prepares CUDA without creating a local `.env`. Set the SSH alias and absolute worker path in the controller’s `.env`.

```dotenv
FORMA_RENDER_HOST=renderer
FORMA_RENDER_ROOT=/srv/forma-render
```

## Remote simulation

Choose one of the following options.

### Linux workers

Install Docker with NVIDIA GPU support and the same offline Isaac Sim image on each RTX worker. Get its ID with `docker image inspect --format '{{.Id}}' YOUR_IMAGE`. Update the controller's `.env` and follow the [inference steps](../README.md#inference).

```dotenv
FORMA_ISAAC_HOSTS=sim-a,sim-b
FORMA_ISAAC_IMAGE=sha256:replace_with_full_image_digest
FORMA_ISAAC_GPU=0
```

### Windows workstation

Leave the controller's Isaac Sim dispatcher stopped. Copy `workers/` and `tools/` to the RTX workstation. From their parent directory, run the bridge in PowerShell.

```powershell
conda create -y -n forma-bridge python=3.13
conda activate forma-bridge
$env:FORMA_CONTROLLER_HOST = "controller"
$env:FORMA_CONTROLLER_ROOT = "/srv/forma-controller"
$env:FORMA_ISAAC_PYTHON = "C:\path\to\isaac-sim\python.bat"
python -B -u workers/bridge.py --relay 0 --idle 0
```

Once the bridge is ready, the controller reuses it automatically. Run `bash tools/run.sh /path/to/room.jpg` on the controller.
