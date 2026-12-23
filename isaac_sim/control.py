"""Manage the project-local Isaac dispatcher. No rendering is submitted here."""
from pathlib import Path
import argparse, fcntl, hashlib, json, os, subprocess, sys, time
ROOT = Path(__file__).resolve().parents[1]
STATE = ROOT/'.runtime/isaac_sim'
QUEUE = ROOT/'.runtime/queue'
PROGRAM = Path(__file__).with_name('dispatcher.py').resolve()
PID = STATE/'pid'
DRAIN = STATE/'drain'
WORKER = hashlib.sha256((ROOT/'workers/isaac.py').read_bytes()).hexdigest()

def alive():
    try:
        pid = int(PID.read_text())
        if pid > 1 and os.fsencode(PROGRAM) in Path('/proc', str(pid), 'cmdline').read_bytes().split(b'\0'):
            return pid
    except (OSError, ValueError):
        pass

def heartbeat(bridge=False):
    try:
        hb = json.loads((QUEUE/'heartbeat.json').read_bytes())
        pid = hb['pid']
        if type(pid) is not int or pid <= 1 or hb['worker'] != WORKER:
            return {}
        if hb['status'] not in ('idle', 'busy') or not 0 <= time.time() - hb['utc'] < (70 if bridge else 30):
            return {}
        if bridge:
            # The Windows bridge holds the queue lock through workers/channel.py.
            proc = Path('/proc', str(pid))
            argv = (proc/'cmdline').read_bytes().split(b'\0')
            if not any((proc/'cwd'/os.fsdecode(a)).resolve() == ROOT/'workers/channel.py'
                       for a in argv if a.endswith(b'channel.py')):
                return {}
        elif pid != alive():
            return {}
        return hb
    except (KeyError, ValueError, TypeError, OSError):
        return {}

def start(allow_bridge=False):
    pid = alive()
    if pid:
        if DRAIN.exists() or not heartbeat():
            raise SystemExit('Dispatcher is draining or starting. Check status and dispatcher.log.')
        return
    sys.path.insert(0,str(ROOT/'src'))
    from forma.settings import load_env, ISAAC_VARS
    load_env(ISAAC_VARS)
    allow=ISAAC_VARS | {'PATH','HOME','USER','LANG','SSH_AUTH_SOCK','XDG_RUNTIME_DIR','DISPLAY','XAUTHORITY','NVIDIA_DRIVER_CAPABILITIES'}
    env={k:v for k,v in os.environ.items() if k in allow}
    with (QUEUE/'lock').open('a') as fd:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if allow_bridge and heartbeat(bridge=True):
                return
            raise SystemExit('Simulation queue locked without a matching live worker. Check the bridge or dispatcher.')
        if DRAIN.is_file():
            DRAIN.rename(STATE/('drained-'+str(time.time_ns())))
        with (STATE/'dispatcher.log').open('ab') as log:
            proc = subprocess.Popen([sys.executable, '-Bu', str(PROGRAM)],
                stdin=subprocess.DEVNULL, stdout=log, stderr=log, env=env, cwd=ROOT, start_new_session=True)
        PID.write_text(str(proc.pid))
    for _ in range(90):
        if proc.poll() is not None:
            break
        if heartbeat():
            return
        time.sleep(.2)
    raise SystemExit('No valid dispatcher heartbeat. Check the Isaac Sim settings in .env and .runtime/isaac_sim/dispatcher.log.')

def stop():
    if alive():
        if any(not (p.parent/'result.json').exists() for p in (ROOT/'runs').glob('*/process.json')
               if not p.parent.is_symlink() and Path('/proc',str(json.loads(p.read_bytes())['pid'])).exists()):
            raise SystemExit('A scene job is still running. Leave the dispatcher active.')
        DRAIN.touch()
        for _ in range(240):
            if not alive():
                break
            time.sleep(.5)
        if alive():
            raise SystemExit('Drain requested. Waiting for running jobs or cleanup.')

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('start','status','stop','ensure'))
    action = parser.parse_args().action
    os.umask(0o077)
    for d in (STATE, QUEUE):
        if d.is_symlink():
            raise SystemExit('Expected an independent working directory.')
        d.mkdir(parents=True, exist_ok=True)
    with (STATE/'control.lock').open('a') as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if action == 'ensure':
            start(allow_bridge=True)
            raise SystemExit(0)
        if action == 'start':
            start()
        elif action == 'stop':
            stop()
        status = heartbeat()
        pid = alive()
        print(json.dumps(dict(pid=pid, status=status.get('status', 'starting' if pid else 'stopped'),
            device=status.get('device'), active=status.get('active',{}), queue=str(QUEUE),
            local_queue=True), ensure_ascii=False))
