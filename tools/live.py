"""Read-only, loopback-only monitor for the existing WorldAgent run directory."""
import argparse
import io
import json
import math
import os
import re
import secrets
import shutil
import sys
import time
from datetime import datetime
from functools import lru_cache
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
JOB = re.compile(r"[a-zA-Z0-9_]{1,100}")
REV = re.compile(r"r[0-9]{3,6}")
LABEL = re.compile(r"[A-Za-z0-9_. -]{1,80}")
STATES = {"PASS", "REVIEW", "FAILED", "HOLD"}
GATES = {"geometry", "draft", "final", "usd", "pilot", "full", "rtx", "migration", "physics"}
VIEWS = {"render": "reference.png", "top": "top.png", "rtx": "full/rtx_Reference.png"}


def regular(path):
    return path.is_file() and path.resolve() == path


def record(path):
    try:
        if regular(path) and path.stat().st_size <= 8 << 20:
            value = json.loads(path.read_bytes())
            if isinstance(value, dict):
                return value
    except (OSError, ValueError):
        pass
    return {}


def jobs():
    paths = []
    for file in RUNS.glob("*/workflow.json"):
        if JOB.fullmatch(file.parent.name) and regular(file):
            paths.append((file.stat().st_mtime_ns, file.parent.name))
    return [name for _, name in sorted(paths, reverse=True)]


def label(value):
    return value if isinstance(value, str) and LABEL.fullmatch(value) else ""


def phase(name, detail, current):
    # A repair can return to a previous stage. Never infer a percentage from event counts.
    if detail == "migration" or name.startswith(("release.", "archive.", "migration.", "structure.gallery")):
        return 5
    if name.startswith(("isaac.", "simulation.", "stress.", "rtx.")) or detail in {
            "usd", "pilot", "full", "rtx", "physics", "isaac_review"}:
        return 4
    if name.startswith(("candidate.", "assembly.", "blender.", "vision.", "review.",
                        "repair.", "rework.", "appearance.", "agent.assembled")):
        return 3
    if name.startswith(("module.", "agent.planned", "agent.modeled", "programs.")):
        return 2
    if name.startswith(("input.", "recognition.", "survey.", "interaction.", "plan.")):
        return 1
    return current


@lru_cache(maxsize=8)
def timeline(path, modified, size):
    """Cache complete event rows until the log changes."""
    events, checks, modules, unresolved = [], {}, {}, []
    revision = ""
    stage = total = calls = 0
    if regular(path):
        with path.open("rb") as stream:
            for line in stream:
                # Writers append a row at a time. Retry a partial final line on the next poll.
                if not line.endswith(b"\n"):
                    break
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(row, dict) or not label(row.get("event")):
                    continue
                name = row["event"]
                rev = label(row.get("revision"))
                if name == "review.selected":
                    rev = label(row.get("selected"))
                if REV.fullmatch(rev):
                    revision = rev
                detail = next((label(row[k]) for k in ("gate", "module", "stage", "mode", "name")
                               if label(row.get(k)) and name != "input.ingested"), "")
                stage = phase(name, detail, stage)
                if name == "plan.committed" and isinstance(row.get("modules"), int):
                    total = row["modules"]
                if name.startswith("module.") and label(row.get("module")):
                    if name in ("module.start", "module.accepted", "module.rework"):
                        modules[row["module"]] = name.split(".")[1]
                if name == "api.end":
                    calls += 1
                if name in ("gate.pass", "gate.fail") and detail in GATES:
                    checks[detail] = {"passed": name == "gate.pass", "revision": revision}
                if name == "review.selected" and detail in GATES and type(row.get("passed")) is bool:
                    checks[detail] = {"passed": row["passed"], "revision": revision, "selected": True}
                if name == "release.review" and isinstance(row.get("unresolved"), list):
                    unresolved = [x for x in row["unresolved"] if label(x) in GATES]
                stamp = str(row.get("timestamp", ""))[11:19]
                events.append(dict(event=name, stage=stage, detail=detail, revision=revision,
                                   time=stamp if re.fullmatch(r"\d\d:\d\d:\d\d", stamp) else ""))
    return dict(events=events, checks=checks, modules=modules, total=total, calls=calls,
                unresolved=unresolved, stage=stage)


def inventory(root):
    items = []
    modules = record(root / "analysis/contract.json").get("modules")
    if not isinstance(modules, list):
        return items
    for item in modules:
        if not isinstance(item, dict) or not label(item.get("id")):
            continue
        box = item.get("box")
        if not (isinstance(box, list) and len(box) == 4 and
                all(isinstance(x, (float, int)) and 0 <= x <= 1000 for x in box)):
            box = None
        types = item.get("object_types") or {}
        labels = {obj.get("physical_type") for obj in types.values() if isinstance(obj, dict)
                  and label(obj.get("physical_type"))} if isinstance(types, dict) else set()
        items.append(dict(id=item["id"], box=box,
                          types=sorted(labels & {"rigid", "articulated", "deformable", "flexible"})))
    return items


def images(root):
    yield "input", root / "input/reference.png"
    yield "layout", root / "analysis/fitted.png"
    for directory in sorted((root / "revisions").glob("r*")):
        if REV.fullmatch(directory.name) and directory.resolve() == directory:
            for kind, name in VIEWS.items():
                yield directory.name + "-" + kind, directory / name
    for kind, name in VIEWS.items():
        yield "delivery-" + kind, root / "delivery" / Path(name).name


@lru_cache(maxsize=64)
def thumbnail(file, modified):
    """Send small previews for the revision strip, especially over SSH."""
    from PIL import Image
    with Image.open(file) as image, io.BytesIO() as out:
        image.thumbnail((200, 140))
        image.convert("RGB").save(out, "JPEG", quality=82)
        return out.getvalue()


def state(root, result, age):
    if label(result.get("status")) in STATES:
        return result["status"]
    pid = record(root / "process.json").get("pid")
    if sys.platform.startswith("linux") and type(pid) is int and pid > 0:
        try:
            args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
            if b"forma.controller" in args and os.fsencode(root) in args:
                return "RUNNING"
        except OSError:
            pass
        return "INTERRUPTED" if age > 10 else "STARTING"
    return "UNKNOWN" if age > 10 else "STARTING"


def snapshot(root):
    workflow = record(root / "workflow.json")
    result = record(root / "result.json")
    try:
        age = time.time() - datetime.fromisoformat(workflow["created"]).timestamp()
    except (KeyError, TypeError, ValueError, OverflowError):
        age = time.time() - (root / "workflow.json").stat().st_mtime
    log = root / "events.jsonl"
    stat = log.stat() if regular(log) else None
    data = timeline(log, stat.st_mtime_ns if stat else None, stat.st_size if stat else 0).copy()
    status = state(root, result, age)
    elapsed = result.get("seconds", age if status in ("STARTING", "RUNNING") else None)
    data.update(job=root.name, status=status, error=label(result.get("type")),
                delivery=label(result.get("revision")),
                seconds=int(elapsed) if type(elapsed) in (int, float) and math.isfinite(elapsed) and elapsed >= 0 else None,
                objects=inventory(root), images={k: str(p.stat().st_mtime_ns)
                                                for k, p in images(root) if regular(p) and p.stat().st_size})
    return data


class Monitor(BaseHTTPRequestHandler):
    def log_message(self, *args):
        # The private session URL must not appear in access logs.
        pass

    def send(self, content_type, content, size=None):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content) if size is None else size))
        self.send_header("Cache-Control", "private, no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'unsafe-inline'; "
                         "script-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        if size is None:
            self.wfile.write(content)
        else:
            shutil.copyfileobj(content, self.wfile)

    def do_GET(self):
        try:
            self.route()
        except (BrokenPipeError, ConnectionResetError):
            return
        except OSError:
            self.send_error(503)

    def route(self):
        url = urlsplit(self.path)
        if not url.path.startswith(self.server.prefix):
            return self.send_error(404)
        route = url.path[len(self.server.prefix):]
        if not route:
            return self.send("text/html; charset=utf-8", Path(__file__).with_suffix(".html").read_bytes())
        params = parse_qs(url.query)
        job = params.get("job", [""])[0]
        if route == "status":
            names = jobs()
            if not job and names:
                job = names[0]
            data = snapshot(RUNS / job) if job in names else None
            body = json.dumps({"jobs": names, "run": data}, separators=(",", ":")).encode()
            return self.send("application/json", body)
        if route == "image" and JOB.fullmatch(job):
            root = RUNS / job
            if regular(root / "workflow.json"):
                key = params.get("view", [""])[0]
                file = dict(images(root)).get(key)
                if file and regular(file):
                    if "thumb" in params:
                        try:
                            return self.send("image/jpeg", thumbnail(file, file.stat().st_mtime_ns))
                        except ImportError:
                            pass
                    with file.open("rb") as f:
                        return self.send("image/png", f, os.fstat(f.fileno()).st_size)
        self.send_error(404)


def serve(port=8765, job=""):
    if not 0 <= port <= 65535:
        raise ValueError("Invalid port")
    with ThreadingHTTPServer(("127.0.0.1", port), Monitor) as server:
        server.prefix = "/" + secrets.token_urlsafe(24) + "/"
        url = f"http://127.0.0.1:{server.server_port}{server.prefix}"
        print("Open", url + ("?job=" + job if job else ""), flush=True)
        print("Keep this link private. Ctrl+C stops the monitor only.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    serve(parser.parse_args().port)
