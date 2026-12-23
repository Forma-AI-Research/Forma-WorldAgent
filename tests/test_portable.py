"""Offline checks for private configuration and the two render/verification routes."""
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from forma import compute, settings, brain
from tools import start

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    for key in settings.MODEL_VARS | settings.ISAAC_VARS | settings.RENDER_VARS:
        monkeypatch.delenv(key, raising=False)


def test_config_scope_and_permissions(tmp_path, monkeypatch):
    cfg = tmp_path / ".env"
    cfg.write_text("FORMA_MODEL=fixture\nFORMA_API_KEY=private-test-value\nFORMA_GPU_INDEX=2\n")
    cfg.chmod(0o644)
    with pytest.raises(ValueError):
        settings.load_env(settings.ISAAC_VARS, tmp_path)
    cfg.chmod(0o600)
    settings.load_env(settings.ISAAC_VARS, tmp_path)
    assert os.environ["FORMA_GPU_INDEX"] == "2"
    assert "FORMA_API_KEY" not in os.environ
    monkeypatch.setenv("FORMA_MODEL", "manual")
    settings.load_env(settings.MODEL_VARS, tmp_path)
    assert settings.credential() == "private-test-value"
    assert settings.model_settings()[1] == "manual"
    assert "FORMA_API_KEY" not in compute.safe_env()


def test_missing_or_ambiguous_key(monkeypatch, tmp_path):
    with pytest.raises(ValueError):
        settings.credential()
    key = tmp_path / "secret"
    key.write_text("unit-test-placeholder\n")
    key.chmod(0o600)
    monkeypatch.setenv("FORMA_API_KEY_FILE", str(key))
    assert settings.credential() == "unit-test-placeholder"
    monkeypatch.setenv("FORMA_API_KEY", "conflict")
    with pytest.raises(ValueError):
        settings.credential()


@pytest.mark.parametrize("url", ["http://example.invalid/v1","https://user:pass@example.invalid/v1",
                                  "https://example.invalid/v1?token=dummy"])
def test_endpoint_policy(monkeypatch, url):
    monkeypatch.setenv("FORMA_API_BASE", url)
    with pytest.raises(ValueError):
        settings.model_settings()


def test_auth_schemes(monkeypatch):
    for auth, key, value in (("api-key","api-key","abc"),("bearer","Authorization","Bearer abc")):
        monkeypatch.setattr(brain, "AUTH", auth)
        assert brain.auth_headers("abc") == {key:value}


def test_single_device_movie(monkeypatch):
    monkeypatch.setattr(compute.time,"sleep",lambda _:None)
    monkeypatch.setattr(compute.subprocess,"check_output",lambda *a,**kw:"0, GPU-test, 512, 7900, 0")
    cards, _, history = compute.resources(True)
    assert cards == [(0, "GPU-test")] and len(history) == 3
    assert compute.command(["nvidia-smi"]) == ["nvidia-smi"]


def test_explicit_cpu(monkeypatch):
    monkeypatch.setenv("FORMA_RENDER_DEVICE","cpu")
    with patch.object(compute.subprocess, "check_output", side_effect=AssertionError):
        assert compute.resources(False)[0] == [(0,"CPU")]


def test_remote_render_is_opt_in(monkeypatch):
    monkeypatch.setenv("FORMA_RENDER_HOST","-oProxyCommand=x")
    monkeypatch.setenv("FORMA_RENDER_ROOT","/srv/render")
    with pytest.raises(ValueError):
        compute.command(["true"])
    monkeypatch.setenv("FORMA_RENDER_HOST","renderer")
    cmd = compute.command(["echo","one argument"])
    assert cmd[0]=="ssh" and "StrictHostKeyChecking=yes" in cmd
    assert cmd[-2:] == ["renderer","echo 'one argument'"]


@pytest.mark.parametrize("skip_action_freeze", [False,True])
def test_snapshot(tmp_path,monkeypatch,skip_action_freeze):
    root=tmp_path/"project"
    root.mkdir()
    for name in ("src","tools","workers","tests","docs"):
        (root/name).symlink_to(ROOT/name)
    (root/"policy.json").write_bytes((ROOT/"policy.json").read_bytes())
    (root/".runtime").mkdir()
    for name in ("sat.so","project.so"):
        (root/".runtime"/name).write_bytes(b"fixture")
    (root/".env").write_text("FORMA_MODEL=test-model\nFORMA_API_KEY=private-test-value\n")
    (root/".env").chmod(0o600)
    photo=tmp_path/"test.png"
    photo.write_bytes(b"fixture")
    monkeypatch.setattr(start,"ROOT",root)
    monkeypatch.setenv("FORMA_MODEL","test-model")
    monkeypatch.setenv("FORMA_API_KEY","private-test-value")
    with patch.object(start.subprocess,"Popen",return_value=SimpleNamespace(pid=123)) as launch:
        start.launch(photo,compact=True,skip_action_freeze=skip_action_freeze)
    job=next((root/"runs").iterdir())
    raw=(job/"workflow.json").read_text()
    assert "private-test-value" not in raw and str(root) not in raw
    info=json.loads(raw)
    assert info["compute_host"]=="local" and info["policy"]["freeze_actions"] is (not skip_action_freeze)
    assert "interaction" not in info["policy"]
    assert "src/forma/settings.py" in info["files"] and ".env" not in info["files"]
    assert launch.call_args.args[0][0] == sys.executable
    assert launch.call_args.kwargs["env"]["FORMA_MODEL"] == "test-model"


def test_isaac_routes(monkeypatch):
    from isaac_sim import dispatcher as d
    monkeypatch.setattr(d, "HOSTS", {"local":None, "worker-0":"worker"})
    monkeypatch.setattr(d, "LAUNCHER", "/example/python.sh")
    monkeypatch.setattr(d, "IMAGE", "sha256:"+"1"*64)
    args=["a"*32,"b"*64,"GPU-"+"0"*36,"job"]
    local=d.command("local", *args)
    assert local[0]==sys.executable and local[2].endswith("runner.py")
    assert "docker" not in local and "ssh" not in local
    remote=d.command("worker-0", *args)
    assert remote[:2]==["docker","run"] and "--network" in remote
    monkeypatch.setattr(d,"INDEX",0)
    monkeypatch.setattr(d,"execute",lambda *a: b"0, GPU-"+b"0"*36+b", NVIDIA RTX fixture\n")
    assert d.choose("local")==args[2]

def test_native_isaac_exchange(tmp_path,monkeypatch):
    """Exercise the real request/response transport with a stub simulator."""
    import io
    import zipfile
    from isaac_sim import dispatcher as d

    def executable(name, body):
        p = tmp_path / name
        p.write_text(body)
        p.chmod(0o700)
        return str(p)

    uuid = "GPU-" + "0" * 36
    executable("nvidia-smi", "#!/bin/sh\necho '0, " + uuid + ", NVIDIA RTX fixture'\n")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    sim = executable("python.sh", """#!/usr/bin/env python3
import os,json
from pathlib import Path
root=Path(os.environ['FORMA_TEST_ROOT'])
cfg=json.loads((root/'test.json').read_text())
assert os.environ['FORMA_ACTIVE_GPU']=='0'
result=dict(status="DONE",mode=cfg['mode'],worker_sha256=cfg['worker'],sha256=cfg['sha256'],wall_s=0)
(root/'observations/result.json').write_text(json.dumps(result))
""")
    monkeypatch.setattr(d,"HOSTS",{"local":None})
    monkeypatch.setattr(d,"aliases",[])
    monkeypatch.setattr(d,"INDEX",0)
    monkeypatch.setattr(d,"LAUNCHER",sim)
    d.prepare()
    folder = tmp_path / ("a"*32)
    folder.mkdir()
    scene = b"synthetic transport test"
    cfg = dict(sha256=d.digest(scene),worker=d.HASH,mode="pilot",textures={})
    with zipfile.ZipFile(folder/"request.zip","w") as z:
        z.writestr("scene.usd",scene)
        z.writestr("scene.json","{}")
        z.writestr("test.json",json.dumps(cfg))
    (folder/"ready").write_text(d.digest((folder/"request.zip").read_bytes()))
    with zipfile.ZipFile(io.BytesIO(d.launch("local",folder))) as z:
        meta=json.loads(z.read("transport.json"))
        assert meta["scene"]==cfg["sha256"] and meta["image"]=="native"
        assert meta["host"]=="local" and uuid.encode() not in z.read("transport.json")


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    """Isolate the dispatcher and stop the test at controller handoff."""
    import shutil
    import subprocess
    root = tmp_path / "single command"
    for name in ("tools/run.sh", "tools/start.py", "isaac_sim/control.py",
                 "isaac_sim/dispatcher.py", "isaac_sim/runner.py", "manifest.json", "workers/isaac.py", "workers/channel.py",
                 "src/forma/settings.py", "src/forma/__init__.py", "policy.json"):
        (root/name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT/name, root/name)
    runtime = root / ".runtime"
    runtime.mkdir()
    (runtime/"python").symlink_to(sys.executable)
    (runtime/"env").write_text('export PYTHONPATH="$PWD/src"\n')
    for name in ("sat.so", "project.so"):
        (runtime/name).touch()
    (root/"src/forma/controller.py").write_text(
        "from pathlib import Path\nPath('result.json').write_text('{}')\n")
    (root/"scene.png").write_bytes(b"fixture")
    (root/".env").write_text("FORMA_MODEL=fixture\n")
    (root/".env").chmod(0o600)
    monkeypatch.setenv("FORMA_API_KEY", "private-test-value")
    monkeypatch.delenv("CONDA_PREFIX", raising=False)
    monkeypatch.setenv("PATH", str(root) + os.pathsep + "/usr/bin:/bin")
    monkeypatch.chdir(root)
    def run(*args, check=True):
        return subprocess.run(["bash", "tools/run.sh", *args], capture_output=True,
                              text=True, timeout=30, check=check)
    try:
        yield root, run
    finally:
        if (runtime/"isaac_sim/pid").exists():
            subprocess.run([sys.executable, "isaac_sim/control.py", "stop"],
                           check=True, capture_output=True, timeout=12)


def test_run_dispatcher(launcher, monkeypatch):
    import subprocess
    import time
    from concurrent.futures import ThreadPoolExecutor
    root, run = launcher
    state = root/".runtime/isaac_sim"
    assert "usage" in run("--help").stdout
    assert run("missing.png", check=False).returncode
    assert not (state/"pid").exists()
    monkeypatch.setenv("FORMA_ISAAC_PYTHON", str(root/"missing-launcher"))
    failed = run("scene.png", check=False)
    assert failed.returncode and "No job was submitted" in failed.stderr
    assert not (root/"runs").exists()

    gpu = root/"nvidia-smi"
    gpu.write_text("#!/bin/sh\necho '0, GPU-" + "0"*36 + ", NVIDIA RTX fixture'\n")
    gpu.chmod(0o700)
    monkeypatch.setenv("FORMA_ISAAC_PYTHON", sys.executable)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [json.loads(p.stdout) for p in pool.map(run, ["scene.png"] * 2)]
    assert jobs[0]["job"] != jobs[1]["job"]
    pid = (state/"pid").read_text()
    jobs.append(json.loads(run("scene.png").stdout))
    assert (state/"pid").read_text() == pid
    status = subprocess.check_output([sys.executable, "isaac_sim/control.py", "status"])
    assert json.loads(status)["status"] == "idle"
    for _ in range(100):
        if all((Path(j["path"])/"result.json").is_file() for j in jobs):
            break
        time.sleep(.05)
    else:
        pytest.fail("controller handoff did not finish")
    assert (state/"dispatcher.log").read_text().count("acquired") == 1


def test_run_bridge(launcher):
    import hashlib
    import subprocess
    root, run = launcher
    queue = root/".runtime/queue"
    def send(proc, **kwargs):
        meta = dict(size=0, sha256=hashlib.sha256(b"").hexdigest(), **kwargs)
        proc.stdin.write(json.dumps(meta).encode() + b"\n")
        proc.stdin.flush()
    proc = subprocess.Popen([sys.executable, "-Bu", "workers/channel.py"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        welcome = json.loads(proc.stdout.readline())
        send(proc, op="ready", worker=welcome["worker"])
        assert json.loads(proc.stdout.readline())["op"] == "tick"
        assert json.loads(run("scene.png").stdout)["job"]
        heartbeat = queue/"heartbeat.json"
        hb = json.loads(heartbeat.read_bytes())
        hb["utc"] = 0
        heartbeat.write_text(json.dumps(hb))
        assert run("scene.png", check=False).returncode
        assert not (root/".runtime/isaac_sim/pid").exists()
        assert len(list((root/"runs").iterdir())) == 1
        send(proc, op="finish")
    finally:
        proc.stdin.close()
        proc.wait(timeout=5)
