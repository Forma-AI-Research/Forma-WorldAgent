"""Build a source-only archive from verified files without traversing runtime data."""

import argparse
import io
from pathlib import Path
import tarfile

from check_release import ROOT, sources

README_ASSETS = {
    "assets/header.svg",
    "assets/header-mobile.svg",
    "assets/performance.svg",
    "assets/performance-mobile.svg",
    "assets/inference-monitor.gif",
    "assets/forma-worldagent-preview.png",
    "assets/forma-worldagent.png",
    "assets/project-page.svg",
    "assets/forma-worldbench.svg",
}


def package(output):
    files = sources()
    files["manifest.json"] = ROOT / "manifest.json"
    for name in files:
        if name in README_ASSETS:
            continue
        path = Path(name)
        if (path.parts[0] not in {"src", "tools", "tests", "docs", "workers", "isaac_sim"}
                and name not in {"README.md", "LICENSE", "VERSION", "manifest.json", "policy.json",
                                 "pytest.ini", "requirements.txt", ".gitignore"}):
            raise ValueError("Unexpected release path: " + name)
        if path.suffix not in {".py", ".md", ".cpp", ".sh", ".ps1", ".html"} and len(path.parts)>1:
            raise ValueError("Unexpected extension: " + name)
    with tarfile.open(output, "x:gz", format=tarfile.USTAR_FORMAT) as archive:
        for name, path in sorted(files.items()):
            data = path.read_bytes()
            entry = tarfile.TarInfo("Forma-WorldAgent/" + name)
            entry.mode = 0o755 if name.endswith(".sh") else 0o644
            entry.size = len(data)
            archive.addfile(entry, io.BytesIO(data))
    return len(files)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    print("Packaged", package(parser.parse_args().output), "files")
