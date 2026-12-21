<h1 align="center">Forma-WorldAgent</h1>

<h3 align="center">Efficient Agentic World Generation<br>via Physical Constraints and Scene Dependencies</h3>

<p align="center">Forma AI Research</p>

<p align="center">
  <a href="https://forma-ai-research.github.io/Forma-WorldAgent/"><img src="assets/project-page.svg" alt="Project Page" width="184" height="44"></a>
</p>

[![Forma-WorldAgent workflow showing planning, modeling, assembly, and review](assets/forma-worldagent-preview.png)](https://raw.githubusercontent.com/Forma-AI-Research/Forma-WorldAgent/main/assets/forma-worldagent.png)

From a single image, four agents plan the layout, model objects in parallel, assemble the 3D scene, and check its appearance and physics. **Constraint-Guided Adaptive Repair** matches each violation to a local adjustment, a bounded parameter edit, or a module rebuild. **Dependency-Guided Incremental Reconstruction** uses the scene graph to update only affected objects. When the resized desk’s drawer hits the chair, the system shifts the chair and leaves the bookshelf in place.

## TODO

- [ ] Release the code and inference scripts.
- [ ] Publish the technical report.
- [ ] Release Forma-WorldAgent-Benchmark and the evaluation scripts.
