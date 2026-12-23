<h3 align="center">
  <picture>
    <source media="(max-width: 600px)" srcset="assets/header-mobile.svg">
    <img src="assets/header.svg" width="100%" alt="Forma-WorldAgent — Efficient Agentic World Generation via Physical Constraints and Scene Dependencies">
  </picture><br>
  Forma AI Research Team
</h3>

<p align="center">
  <a href="https://forma-ai-research.github.io/Forma-WorldAgent/"><img src="assets/project-page.svg" alt="Project Page" width="184" height="52" align="middle"></a> &nbsp;
  <picture><img src="assets/forma-worldbench.svg" alt="Hugging Face · Forma-WorldBench (Coming Soon)" width="324" height="52" align="middle"></picture>
</p>

## Overview

[![Forma-WorldAgent workflow showing planning, modeling, assembly, and review](assets/forma-worldagent-preview.png)](assets/forma-worldagent.png)

From a single image, four agents plan the layout, model objects in parallel, assemble the 3D scene, and check its appearance and physics. **Constraint-Guided Adaptive Repair** matches each violation to a local adjustment, a bounded parameter edit, or a module rebuild. **Dependency-Guided Incremental Reconstruction** uses the scene graph to update only affected objects. When the resized desk’s drawer hits the chair, the system shifts the chair and leaves the bookshelf in place.

## Performance

We evaluated five methods on **30 scenes** from [HARMONY300](https://huggingface.co/datasets/ShufanSun/harmony), using one RGB image per scene. Forma-WorldAgent averaged **$5.58** and **36.7 minutes** per scene, with an N-CLIP score of **0.061** compared with AHa-3D’s **0.057**.

<picture>
  <source media="(max-width: 760px)" srcset="assets/performance-mobile.svg">
  <img src="assets/performance.svg" alt="Mean N-CLIP versus model cost and build time. Compared with AHa-3D, Forma-WorldAgent cut model cost by 67% and build time by 44%, with a 0.004 higher N-CLIP score." width="100%">
</picture>

Lower is better on both axes. [Explore the interactive results](https://forma-ai-research.github.io/Forma-WorldAgent/#results).

## TODO List

- [x] 🚀 Release **Forma-WorldAgent 1.0** setup and inference code for rigid and articulated objects.
- [ ] 🧩 Extend **Forma-WorldAgent** with support for modeling deformable and flexible objects.
- [ ] 📄 Publish the **Forma-WorldAgent technical report** on our approach and evaluation results.
- [ ] 📊 Release **Forma-WorldBench** and the evaluation scripts for interactive 3D scene generation.

## Setup

Use Ubuntu x86-64, an NVIDIA RTX GPU, Conda, GCC with C++17 support, and [Isaac Sim 6.0.1](https://docs.isaacsim.omniverse.nvidia.com/6.0.1/installation/requirements.html).

To run rendering or simulation on another machine, see the [distributed setup guide](docs/operations.md).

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

The script starts or reuses the Isaac Sim dispatcher and prints a job ID. For live progress, add `--live` to the command and open the printed link in your browser. Inspect objects and checks, or compare each render with the input.

Press Ctrl+C to close the monitor while inference continues. Reconnect with `python tools/live.py`. For a remote controller, forward port 8765 with `ssh -N -L 8765:127.0.0.1:8765 controller`, replacing `controller` with your SSH alias.

Extract `runs/<job_id>/delivery/scene_runtime.zip` and open `scene.blend` or `scene.usd` alongside the textures.

The configured model service receives the image. Keep `.env`, `samples/` and `runs/` private.

### Live monitor

This replay shows how to locate objects, compare renders with the input, and inspect simulation results.

![Live monitor replay showing object selection, layout, render comparison, revision history, and simulation checks](assets/inference-monitor.gif)

## License

The code is available for **noncommercial use only** under the [PolyForm Noncommercial License 1.0.0](LICENSE).

Third-party software, datasets, and media retain their own licenses. See the [third-party notices](https://forma-ai-research.github.io/Forma-WorldAgent/THIRD_PARTY_NOTICES.txt).
