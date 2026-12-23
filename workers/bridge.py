"""Run on the RTX host. Only a locally pinned script can be executed by this broker."""
from pathlib import Path
import threading
import os,sys,io,subprocess,hashlib,re,time,zipfile,json,shutil,platform,argparse,contextlib
HERE=Path(__file__).resolve().parent
WORKER=HERE/'isaac.py'
import shlex
ROOT=os.getenv('FORMA_CONTROLLER_ROOT','')
REMOTE=os.getenv('FORMA_CONTROLLER_HOST','')
DEFAULT=os.getenv('FORMA_ISAAC_PYTHON','')
def controller_root():
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*',REMOTE) or not ROOT.startswith('/'):
        raise ValueError('Set FORMA_CONTROLLER_HOST and FORMA_CONTROLLER_ROOT')
    return shlex.quote(ROOT)
def log(*s):print(time.strftime('%Y-%m-%d %H:%M:%S'),*s,flush=True)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(cond,text):
    if not cond:raise ValueError(text)
def send(proc,meta,b=b''):
    proc.stdin.write(json.dumps({**meta,'size':len(b),'sha256':hashlib.sha256(b).hexdigest()}).encode()+b'\n')
    if b:proc.stdin.write(b)
    proc.stdin.flush()
def read(proc):
    line=proc.stdout.readline(4000)
    if not line:raise EOFError('channel closed')
    m=json.loads(line)
    check(0<=m['size']<768*1024**2,'invalid packet size')
    data=proc.stdout.read(m['size'])
    check(len(data)==m['size'] and m['sha256']==hashlib.sha256(data).hexdigest(),'packet digest')
    return m,data
def extract(data,folder):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        check(sum(i.file_size for i in z.infolist())<2300*1024**2,'oversized stage')
        for item in z.infolist():
            check(re.fullmatch(r'scene\.(usd|json)|test\.json|textures/[A-Za-z][A-Za-z0-9_]{0,88}\.png',item.filename),'unexpected input')
            dest=folder/item.filename
            dest.parent.mkdir(exist_ok=True)
            with dest.open('xb') as dst,z.open(item) as src:shutil.copyfileobj(src,dst)
    cfg=json.loads((folder/'test.json').read_text(encoding='utf8'))
    check(sha(folder/'scene.usd')==cfg['sha256'],'invalid scene')
    check(cfg['worker']==sha(WORKER),'verification worker revision mismatch')
    check(cfg['mode'] in ('full','portable','pilot','meter'),'unknown mode')
    for i in cfg.get('views',[]):check(re.fullmatch(r'Reference|Detail\d\d',i),'camera id')
    for name,expected in cfg['textures'].items():
        check(re.fullmatch(r'textures/[A-Za-z0-9_]+\.png',name) and sha(folder/name)==expected,'texture digest mismatch')
    return cfg
def process(proc,job,data,args,device):
    check(re.fullmatch('[a-f0-9]{32}',job),'invalid request ID')
    folder=HERE/'work'/job
    reply=folder/'result.zip'
    if reply.is_file():
        with zipfile.ZipFile(reply) as z:
            meta=json.loads(z.read('transport.json'))
        check(meta['job']==job and meta['worker']==sha(WORKER) and
              meta['received']==hashlib.sha256(data).hexdigest(),'stale simulation response')
        return reply.read_bytes()
    folder.mkdir(parents=True,exist_ok=True)
    launch=folder/('trial%02d'%len(list(folder.glob('trial*'))))
    launch.mkdir();out=launch/'observations';out.mkdir()
    status=dict(job=job,worker=sha(WORKER),received=hashlib.sha256(data).hexdigest(),device=device,rc=-1)
    try:
        cfg=extract(data,launch);log('start',job,cfg['mode'],cfg['sha256'][:16])
        status['scene']=cfg['sha256']
        temp=HERE/'temp';temp.mkdir(exist_ok=True)
        env={k:v for k,v in os.environ.items() if k.upper() not in ('PYTHONHOME','PYTHONPATH') and 'OPENAI' not in k.upper() and not k.startswith('FORMA_API_')}
        env.update(FORMA_TEST_ROOT=str(launch),TMP=str(temp),TEMP=str(temp),PYTHONUTF8='1',PYTHONNOUSERSITE='1',
            OMNI_KIT_DISABLE_TELEMETRY='1')
        command=[str(args.sim),str(WORKER)]
        start=time.monotonic()
        connected=True
        with (out/'sim.log').open('wb') as stream:
            child=subprocess.Popen(command,env=env,cwd=HERE,stdout=stream,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,
                     creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:
                while True:
                    try:
                        status['rc']=child.wait(timeout=8)
                        break
                    except subprocess.TimeoutExpired:
                        if time.monotonic()-start>args.timeout:raise TimeoutError('test time limit')
                        if connected:
                            try:send(proc,dict(op='tick',job=job))
                            except OSError:
                                # Finish the approved simulation, cache its checked
                                # response, and return it on redelivery of this ID.
                                connected=False
                                log('awaiting reconnect after simulation',job)
            except BaseException:
                if child.poll() is None:
                    if os.name=='nt':subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],capture_output=True)
                    else:child.terminate()
                    child.wait(timeout=40)
                raise
        status['wall_s']=round(time.monotonic()-start,3)
    except Exception as ex:status['error']=str(ex)
    (out/'transport.json').write_text(json.dumps(status,indent=2),encoding='utf8')
    with zipfile.ZipFile(folder/'pack.tmp','w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for p in sorted(out.iterdir()):
            if p.is_file() and re.fullmatch(r'[A-Za-z0-9_]+\.(png|npz|json|log)',p.name):z.write(p,p.name)
    (folder/'pack.tmp').replace(reply)
    log('complete',job,status['rc'],status.get('error',''),reply.stat().st_size)
    return reply.read_bytes()
def relay_port(base,attempt):
    check(0<=base<=65535,'invalid relay base')
    return base+attempt%min(4,65536-base) if base else 0
def relay_lanes(base):
    """Use one independent pair of alternate ports per SSH connection."""
    relay_port(base,0)
    if not base:return []
    candidates=list(range(base,min(base+4,65536)))
    return [candidates[i::2] for i in range(min(2,len(candidates)))]

def ssh_command():
    # Do not join a ControlMaster that might be closed by another client.
    return ['ssh','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=8','-o','ControlMaster=no',
            '-o','ControlPath=none','-o','ServerAliveInterval=10','-o','ServerAliveCountMax=9']

def tunnel_command(base,port):
    check(any(port in lane for lane in relay_lanes(base)),'invalid forward')
    forward='127.0.0.1:'+str(port)+':api.openai.com:443'
    return ssh_command()+['-o','ExitOnForwardFailure=yes','-R',forward,REMOTE,
        'cd '+controller_root()+' && .runtime/python -Bu workers/channel.py --forward %d %d %s'%(base,port,sha(WORKER))]

def close_channel(proc):
    with contextlib.suppress(Exception):proc.stdin.close()
    try:proc.wait(6)
    except subprocess.TimeoutExpired:
        proc.terminate()
        with contextlib.suppress(subprocess.TimeoutExpired):proc.wait(4)

def keep_tunnel(base,lane,stop):
    i=0
    while not stop.is_set():
        proc=None
        port=lane[i%len(lane)]
        try:
            proc=subprocess.Popen(tunnel_command(base,port),stdin=subprocess.PIPE,
                        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            while not stop.wait(.6) and proc.poll() is None:pass
            if not stop.is_set():log('forward exited',port,proc.poll())
        except OSError as exc:log('forward unavailable',port,type(exc).__name__)
        finally:
            if proc is not None:close_channel(proc)
        i+=1
        stop.wait(min(8.,1+i*.6))

@contextlib.contextmanager
def forwarders(base):
    """Channel restarts never close the SSH sockets carrying model replies."""
    stop=threading.Event()
    threads=[]
    try:
        for lane in relay_lanes(base):
            t=threading.Thread(target=keep_tunnel,args=(base,lane,stop),daemon=True)
            t.start()
            threads.append(t)
        yield
    finally:
        stop.set()
        for t in threads:t.join(timeout=12)

def worker_command():
    return ssh_command()+[REMOTE,'cd '+controller_root()+' && .runtime/python -Bu workers/channel.py']

def serve(args,attempt=0):
    port=args.relay
    proc=subprocess.Popen(worker_command(),stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:
        device=subprocess.check_output(['nvidia-smi','--query-gpu=name,driver_version','--format=csv,noheader'],text=True).strip()
        m,_=read(proc)
        check(m.get('op')=='welcome' and m['worker']==sha(WORKER),'Local and remote runner mismatch. Check pinned scripts.')
        send(proc,dict(op='ready',worker=sha(WORKER),device=device,relay_base=args.relay,relay_port=port))
        log('ready',device,'worker',m['worker'],'relay',port)
        started=time.monotonic()
        while True:
            m,data=read(proc);op=m['op']
            if op=='tick':
                if args.idle and time.monotonic()-started>args.idle:
                    send(proc,dict(op='finish'));return
                send(proc,dict(op='tick'))
            elif op=='run':
                response=process(proc,m['job'],data,args,device)
                send(proc,dict(op='result',job=m['job']),response)
                del data,response
                m,_=read(proc);check(m['op']=='accepted','server ACK')
                started=time.monotonic()
            else:raise ValueError('unexpected packet')
    finally:
        close_channel(proc)
if __name__=='__main__':
    opt=argparse.ArgumentParser()
    opt.add_argument('--sim',type=Path,default=Path(DEFAULT))
    opt.add_argument('--relay',type=int,default=0)
    opt.add_argument('--timeout',type=int,default=2400)
    opt.add_argument('--idle',type=int,default=6*3600)
    args=opt.parse_args()
    check(args.sim.is_file(),'Isaac launcher missing')
    with forwarders(args.relay):
        for n in range(30):
            try:
                serve(args,n);break
            except (OSError,EOFError,subprocess.SubprocessError) as exc:
                log('reconnect',n,str(exc));time.sleep(min(6,1+n))
        else:raise SystemExit('bridge reconnect attempts exhausted')
