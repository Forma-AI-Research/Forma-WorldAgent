# Forma-WorldAgent

[Project page](https://forma-ai-research.github.io/Forma-WorldAgent/) · [Explore the 15 worlds](https://forma-ai-research.github.io/Forma-WorldAgent/#worlds) · [Research overview](../README.md)

This directory contains the Forma-WorldAgent project website. Compare input images with reconstructed scenes, interact with rigid bodies in the browser, and explore the dependencies between objects.

## Preview

Use Node.js 24 and a browser with WebGL 2. Run the commands below from the `website/` directory. On Windows, double-click `本地预览.cmd`. On a fresh checkout it installs dependencies and builds the preview. For manual setup or after editing the source, run the following commands.

```sh
npm ci
npm run build
npm run preview
```

Open [the project page](http://127.0.0.1:5197/Forma-WorldAgent/) or [01 Worlds](http://127.0.0.1:5197/Forma-WorldAgent/#worlds). The server listens on the local computer. Development mode is available with `npm run dev`.

## Page assets

- `demo15/` and `public/demo15/` contain the gallery interface, comparison images, MuJoCo rigid bodies, deformable surfaces and recorded Isaac Sim motion. In E1, E2, M1 and C1, drag the fabric or use Lift fabric to pick it up and Release to let it fall. The live cloth solver approximates contact and runs separately from Isaac Sim replay. Each scene loads on demand. The archive version identifies the full set of seven files for that scene.
- `public/inspector/` contains the geometry and thumbnails for the three interactive examples in Properties.
- `public/homelab/`, `public/tour/`, `public/method/` and `public/applications/` hold the other sections. MP4 videos are encoded for web playback with WebM alternatives. `public/harmony-pilot.json` is the benchmark snapshot bundled with this release.

## Research use and licenses

The interactive demos are for non-commercial scientific research and academic communication. Code licenses apply separately from the terms for datasets, images, scene packages, renders, videos and evaluation data. See the [research use statement, credits and third-party notices](public/THIRD_PARTY_NOTICES.txt).

E1, E2 and E3 use 3D-FRONT renders via HARMONY300. E2 also appears in Properties and Method. Keep the [original 3D-FRONT agreement](public/licenses/3D-FRONT-Agreement.pdf) and notices with the site. Check the applicable terms before reusing or redistributing images and interactive demos.

## Verification

Run `npm test` to check archive identifiers, rigid-body simulation and joint motion for all 15 rooms. With the preview running and Chrome installed, use `node tools/replay-test.mjs` for all 15 live viewers and recorded clips, and `node tools/worlds-test.mjs` for the gallery, Properties and mobile layouts. Other browser tests cover navigation, videos, methods and benchmarks.

## Publishing

GitHub Pages serves the repository’s root-level `docs/` directory on `main`. From `website/`, run `npm run build:pages` to replace the generated files in `../docs/`. Commit the rebuilt site with the source changes. The local preview uses a separate build in `dist/`.
