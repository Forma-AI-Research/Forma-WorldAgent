<h1 align="center">Forma-WorldAgent</h1>

<h3 align="center">Efficient Agentic World Generation<br>via Physical Constraints and Scene Dependencies</h3>

<p align="center">Forma AI Research</p>

<p align="center">
  <a href="https://forma-ai-research.github.io/Forma-WorldAgent/"><img src="assets/project-page.svg" alt="Project Page" width="184" height="52" align="middle"></a> &nbsp;
  <img src="assets/forma-worldbench.svg" alt="Hugging Face · Forma-WorldBench (Coming Soon)" width="324" height="52" align="middle">
</p>

## Overview

[![Forma-WorldAgent workflow showing planning, modeling, assembly, and review](assets/forma-worldagent-preview.png)](assets/forma-worldagent.png)

From a single image, four agents plan the layout, model objects in parallel, assemble the 3D scene, and check its appearance and physics. **Constraint-Guided Adaptive Repair** matches each violation to a local adjustment, a bounded parameter edit, or a module rebuild. **Dependency-Guided Incremental Reconstruction** uses the scene graph to update only affected objects. When the resized desk’s drawer hits the chair, the system shifts the chair and leaves the bookshelf in place.

## TODO List

- [x] 🚀 Release **Forma-WorldAgent 1.0** setup and inference code for rigid and articulated objects.
- [ ] 🧩 Extend **Forma-WorldAgent** with support for modeling deformable and flexible objects.
- [ ] 📄 Publish the **Forma-WorldAgent technical report** on our approach and evaluation results.
- [ ] 📊 Release **Forma-WorldBench** and the evaluation scripts for interactive 3D scene generation.

## Setup

Use Ubuntu x86-64, an NVIDIA RTX GPU, Conda, GCC with C++17 support, and [Isaac Sim 6.0.1](https://docs.isaacsim.omniverse.nvidia.com/6.0.1/installation/requirements.html). [Distributed setup](docs/operations.md)

```bash
conda create -y -n forma-worldagent python=3.13 pip
conda activate forma-worldagent
python -m pip install -r requirements.txt
bash tools/bootstrap.sh
```

Before inference, edit `.env` to set `FORMA_MODEL`, `FORMA_API_KEY_FILE`, and `FORMA_ISAAC_PYTHON`. Use absolute paths for the key file and Isaac Sim’s `python.sh`.

## Inference

Run this command from the project root.

```bash
bash tools/run.sh /path/to/room.jpg
```

The script starts or reuses the Isaac Sim dispatcher and prints a job ID. Check progress with `python tools/status.py`.

Extract `runs/<job_id>/delivery/scene_runtime.zip` and open `scene.blend` or `scene.usd` alongside the textures.

The configured model service receives the image. Keep `.env`, `samples/` and `runs/` private.
