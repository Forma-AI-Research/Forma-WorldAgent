"""Read an accepted delivery and write an offline audit page OUTSIDE the run.

Supports server runs/<id>/delivery and the flattened outputs of tools/collect.py.
Uses the Python standard library and reads local files without contacting the model or workers.
"""
import argparse
import hashlib
import json
import os
import re
import zipfile
from collections import Counter
from pathlib import Path
from urllib.parse import quote


def require(test, reason):
    if not test:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def chain(raw, expected):
    previous = ""
    rows = []
    for n, line in enumerate(raw.splitlines(), 1):
        row = json.loads(line)
        tag = row.pop("event_hash")
        raw_row = json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()
        require(row["seq"] == n and row["parent_hash"] == previous and
                hashlib.sha256(raw_row).hexdigest() == tag, f"broken event chain at {n}")
        previous = tag
        rows.append(row)
    require(rows and {"length": len(rows), "digest": previous} == expected, "unexpected checkpoint")
    return rows


def summary(delivery, events=None, replay=None):
    d = delivery.resolve()
    root = d if (d / "result.json").is_file() else d.parent
    result = read(root / "result.json")
    require(result["status"] == "PASS", "completed releases only")
    manifest = read(d / "SHA256.json")
    needed = {"input.jpg", "reference.png", "rtx_Reference.png", "index.html", "scene_runtime.zip",
              "motion.mp4", "report.json", "REPORT.md", "evidence.zip"}
    require(needed.issubset(manifest), "missing assets")
    for name, sha in manifest.items():
        require(re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", name)
                and (d / name).resolve().parent == d and digest(d / name) == sha, "invalid file " + name)
    r = read(d / "report.json")
    require(r["job"] == root.name and result["revision"] == r["revision"] and
            r["status"] == "PASS" and r["runtime_sha256"] == manifest["scene_runtime.zip"]
            and r["film"]["sha256"] == manifest["motion.mp4"], "release mismatch")
    usd = result["sha256"]
    require(usd == r["usd"]["usd_sha256"] == r["physical"]["version"] == r["portable"]["version"],
            "mismatched USD versions")
    require(all(r[k]["passed"] for k in ("geometry", "visual", "rtx", "physical", "portable",
                                        "film", "usd", "blend")), "check did not pass")
    with zipfile.ZipFile(d / "evidence.zip") as archive:
        event_path = "run/events.jsonl"
        require(archive.getinfo(event_path).file_size < 64 << 20, "oversized event log")
        rows = chain(archive.read(event_path), r["event_checkpoint"])
    require(rows[0]["id"] == r["job"], "wrong event source")
    if events is None and (root / "events.jsonl").is_file():
        events = root / "events.jsonl"
    if events:
        complete = chain(events.read_bytes(), result["events"])
        require(complete[:len(rows)] == rows and complete[-1]["event"] == "job.end"
                and complete[-1]["status"] == "PASS" and complete[-1]["sha256"] == usd, "bad final log")
        rows = complete
    require(sum(e["event"] == "api.end" for e in rows) == r["api"]["calls"], "receipt count")
    if replay:
        validate_replay(read(replay), usd)
    data = {key: r[key] for key in ("job", "revision", "api", "counts", "protocol", "usd", "input",
                                   "film", "positions", "device", "visual", "scan_count")}
    data["visual"] = {k: r["visual"][k] for k in ("mean", "scores", "summary")}
    data.update(mode=r.get("mode", ""), seconds=result["seconds"], checks=r["physical"]["checks"],
                total=result["events"]["length"], events=len(rows), final_hash=result["events"]["digest"],
                archive_events=r["event_checkpoint"]["length"], workflow=rows[0]["workflow"],
                modules=[e["module"] for e in rows if e["event"] == "module.start"])
    data.update(summarize_events(rows))
    receipts = [c for c in data["calls"] if c[2] in ("API", "Reused")]
    require(sum(c[2] == "Reused" for c in receipts) == r["api"].get("reused_exact", 0),
            "recovered call count")
    require(all(e["model"] == r["api"]["model"] for e in rows if e["event"] in ("api.start", "api.end")),
            "model changed")
    if r.get("mode") == "fresh":
        require(not any(e["event"] in ("api.recovered", "programs.recovered") for e in rows),
                "recovery in fresh run")
    return data, root, events


def validate_replay(note, usd):
    require(note["original_sha256"] == note["replayed_sha256"] == usd and
            all(note[k] is True for k in ("data_equal", "mesh_arrays_equal", "bytes_equal_usd",
                                          "texture_hashes_equal")) and note["model_requests"] == 0
            and note["simulation"] == "PASS", "expected matching replay with physics")


def summarize_events(rows):
    # Keep a small allow-list. Command arguments, raw responses and prompts are not displayed.
    stages = []
    calls = []
    current = None
    starts = {}
    counts = Counter()
    reused = {e["id"] for e in rows if e["event"] == "api.recovered"}
    for e in rows:
        name = e["event"]
        counts[name] += 1
        if name in ("job.start", "candidate.start"):
            rev = e.get("revision", "Setup")
            current = dict(rev=rev, begin=e["elapsed_s"], first=e["seq"],
                           decisions=[], issues=[], changes=[], physics=[], reviews=[])
            stages.append(current)
        current["last"] = e["seq"]
        current["end"] = e["elapsed_s"]
        if name == "candidate.rejected":
            current["decisions"].append(e["stage"])
            current["issues"].extend(f"{k} × {v}" for k, v in e["categories"].items())
        elif name == "plan.rejected":
            current["issues"].append(e["section"] + " replanned")
        elif name == "rework.assigned":
            current["changes"].append(f"{e['module']} · {e['category']}")
        elif name == "module.rework":
            current["changes"].append(f"{e['module']} · v{e['version']} local repair")
        elif name == "rework.drive":
            for target, adj in e["new_targets"].items():
                current["changes"].append(f"{target} · spring neutral angle set to {adj['degrees']:.5f}°")
        elif name == "vision.review":
            current["reviews"].append([e["mean"], e["passed"], e["serious"]])
        elif name == "vision.rework":
            current["decisions"].append("visual")
            parts = [x for x in rows[current["first"] - 1:e["seq"]] if x["event"] == "module.accepted"]
            current["changes"].extend(x["module"] + " · Visual edit" for x in parts)
            if e.get("camera"):
                current["changes"].append("Camera adjusted")
            current["changes"].append("Exposure " + str(e["exposure"]))
        elif name == "isaac.verified":
            current["physics"].append([e["mode"], e["passed"], e["gravity_mm"], e["gravity_deg"], e["issues"]])
        elif name == "pilot.passed":
            current["decisions"].append("pilot")
        elif name == "release.passed":
            current["decisions"].append("release")
        elif name in ("api.start", "tool.start", "isaac.send"):
            k = e.get("id", e.get("name", e.get("job")))
            starts[k] = e
        elif name in ("api.end", "tool.end", "isaac.receive"):
            k = e.get("id", e.get("name", e.get("job")))
            a = starts.pop(k)
            if name == "api.end":
                kind, label, status = "API", e["label"], e["status"]
                desc = f"{a['images']} images · {e['input_tokens']:,} in / {e['output_tokens']:,} out"
                detail = f"#{k} · {e['model']} · {a['effort']} · {e['cached_tokens']:,} cached\n{e['response_id']}"
                sha = e["result_sha256"]
                if k in reused:
                    kind, status, desc = "Reused", "reused", "Prior response"
            elif name == "tool.end":
                kind, label, status = "Tool", e["name"], str(e["exit"])
                desc, detail, sha = f"{e['bytes']:,} B", a["log"], e["log_sha256"]
            else:
                kind, label, status = "Simulation", e["mode"], str(e["status"])
                desc, detail, sha = f"{a['size'] / 1048576:.1f} MiB", e["device"], e["response"]
            calls.append([a["seq"], rev, kind, label, round(e["elapsed_s"]-a["elapsed_s"], 1),
                          status, desc, detail, sha])
    require(not starts, "unfinished calls")
    return dict(stages=stages, calls=calls, retries=counts["api.retry"],
                assignments=counts["rework.assigned"], local=counts["module.rework"])


def encode_data(data):
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return text.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")


def build(delivery, output, events=None, replay=None):
    data, root, events = summary(delivery, events, replay)
    out = output.resolve()
    d = delivery.resolve()
    require(out.suffix.lower() == ".html" and not out.is_relative_to(root) and
            (not replay or not out.is_relative_to(replay.resolve().parent)), "choose a page outside the run")
    paths = {name: d/name for name in ("input.jpg", "reference.png", "rtx_Reference.png", "index.html",
                                     "motion.mp4", "REPORT.md", "report.json", "evidence.zip", "scene_runtime.zip")}
    if events:
        paths["events.jsonl"] = events
    if replay:
        paths["replay.json"] = replay
    if (d / "scene").is_dir():
        files = read(d / "report.json")
        for f, expected in (("scene.blend", files["blend"]["sha256"]), ("scene.usd", files["usd"]["usd_sha256"])):
            path = d / "scene" / f
            require(digest(path) == expected, "wrong extracted file " + f)
            paths[f] = path
    data["paths"] = {n: "./" + quote(Path(os.path.relpath(p.resolve(), out.parent)).as_posix(), safe="/")
                     for n, p in paths.items()}
    page = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    require(page.count("<!--DATA-->") == 1, "template mismatch")
    out.parent.mkdir(exist_ok=True, parents=True)
    with out.open("x", encoding="utf-8") as f:
        f.write(page.replace("<!--DATA-->", encode_data(data)))
    return dict(file=str(out), events=data["events"], stages=len(data["stages"])-1,
                calls=len(data["calls"]), sha256=digest(out))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("delivery", type=Path)
    ap.add_argument("output", type=Path)
    ap.add_argument("--events", type=Path, help="optional complete events.jsonl for collected releases")
    ap.add_argument("--replay", type=Path, help="optional replay.json from replay.py --physics")
    print(json.dumps(build(**vars(ap.parse_args())), ensure_ascii=False))
