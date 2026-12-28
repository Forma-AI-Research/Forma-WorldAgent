"""Run Cycles in a temporary workspace, locally or over SSH."""
import os, sys, time, subprocess, shutil, tarfile, tempfile, re, shlex
from pathlib import Path
from .common import BASE,HERE,require,sha,read,dump

from .settings import render_settings

# Stage only render inputs and trusted adapter code. Each machine has its own bpy install.
SSH=['ssh','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=10',
     '-o','ServerAliveInterval=12','-o','ServerAliveCountMax=3']
WRAP=r"""
set -euo pipefail
umask 077
cd "$2"
base="$PWD"
test -x "$base/.runtime/python"
printf 'FORMA_READY\n'
scratch=$(mktemp -d /tmp/forma-render-XXXXXXXXXXXX)
echo "COMPUTE_TMP $scratch" >&2
cleanup() {
  if [[ $scratch =~ ^/tmp/forma-render-[a-zA-Z0-9]{12}$ && -d "$scratch" && ! -L "$scratch" ]]; then
    cd /
    rm -rf -- "$scratch"
    test ! -e "$scratch"
    echo "CLEANED $scratch" >&2
  fi
}
trap cleanup EXIT
trap 'exit 143' TERM HUP INT
cd "$scratch"
export HOME=$scratch TMPDIR=$scratch XDG_CACHE_HOME=$scratch/.cache CUDA_CACHE_PATH=$scratch/.cuda
export PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 OPENBLAS_NUM_THREADS=1
export LD_LIBRARY_PATH="$base/.runtime/lib/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
export PYTHONPATH="$scratch/src"
export FORMA_RENDER_DEVICE="$3" FORMA_GPU_INDEX="$4" FORMA_MIN_FREE_MIB="$5" FORMA_RENDER_BACKEND="$6"
tar --no-same-owner -xf -
"$base/.runtime/python" -Bu -m forma.compute --worker "$1" >&2
tar cf - -T outputs
"""

def command(args):
    cfg=render_settings()
    if cfg['backend']=='local':
        return args
    return [*SSH,os.environ['FORMA_RENDER_HOST'],shlex.join(args)]

def preflight():
    cfg=render_settings()
    base=os.getenv('FORMA_RENDER_ROOT') or str(BASE)
    cmd=['bash','-c','test -x "$1/.runtime/python" && LD_LIBRARY_PATH="$1/.runtime/lib/usr/lib/x86_64-linux-gnu:$LD_LIBRARY_PATH" "$1/.runtime/python" -B -c "import bpy"','--',base]
    subprocess.run(command(cmd),check=True,timeout=90,env=safe_env())
    if cfg['device']=='cuda':
        subprocess.run(command(['nvidia-smi','-i',str(cfg['gpu']),'--query-gpu=index','--format=csv,noheader']),
                       stdout=subprocess.DEVNULL,check=True,timeout=30,env=safe_env())
    return cfg

def safe_env():
    return {k:v for k,v in os.environ.items() if k in
            ('PATH','HOME','LANG','LD_LIBRARY_PATH','SSH_AUTH_SOCK','USER','TMPDIR')}

VALID=r'(?:radiance\.npz|scene\.blend|draft\.blend|meshes\.(?:npz|json)|reference\.png|detail_0[123]\.png|top\.png|frames/(?:clips\.json|shot\d{2}_\d{3}\.png)|compute_\w+\.json|cycles_\w+\.log)'
def available_devices(samples, minimum=4096, index=None):
    """Require one consistently idle card across the sampling window."""
    valid={}
    for n,snapshot in enumerate(samples):
        idle={}
        for row in snapshot:
            i,u,used,free,load=[k.strip() for k in row.split(',')]
            if index is not None and int(i)!=index:
                continue
            if int(free)>=minimum and int(load)<8 and (n==0 or u in valid):
                idle[u]=(max(int(used),valid.get(u,(0,))[0]),int(i))
        valid=idle
    return [(i,u) for u,(_,i) in sorted(valid.items(),key=lambda item:item[1])]

def resources(motion):
    cfg=render_settings()
    threads=max(1,min(12,len(os.sched_getaffinity(0))))
    samples=[]
    if cfg['device']!='cpu':
        for attempt in range(7):
            if attempt:time.sleep(1.1)
            try:
                lines=subprocess.check_output(['nvidia-smi','--query-gpu=index,uuid,memory.used,memory.free,utilization.gpu',
                    '--format=csv,noheader,nounits'],text=True,timeout=12).splitlines()
                samples.append(lines)
                cards=available_devices(samples[-3:],cfg['minimum'],cfg['gpu'])
            except (OSError,subprocess.SubprocessError,ValueError):
                if cfg['device']=='cuda':raise
                break
            if attempt>=2 and cards:
                return cards[:1],threads,samples
        if cfg['device']=='cuda':
            raise RuntimeError('Selected GPU is busy or below FORMA_MIN_FREE_MIB')
    return [(0,'CPU')],threads,samples

def worker(mode):
    start=time.monotonic()
    motion=mode in ('movie','sample')
    devices,threads,samples=resources(motion)
    cpu=devices[0][1]=='CPU'
    print('RESOURCES', [i for i,_ in devices],'THREADS',threads,flush=True)
    subs=[]
    for ix,(i,uuid) in enumerate(devices):
        name=f'cycles_{mode}_{i}.log'
        env=dict(os.environ,CUDA_VISIBLE_DEVICES='' if cpu else uuid,FORMA_CUDA='0' if cpu else '1',
                 FORMA_THREADS=str(threads),FORMA_RANK=str(ix),FORMA_WIDTH=str(len(devices)),OMP_NUM_THREADS=str(threads))
        cmd=[sys.executable,'-Bu','-m','forma.film','stage','stage/full','stage/frames']+(['--pilot'] if mode=='sample' else []) if motion else [
            sys.executable,'-Bu','-m','forma.blender','stage',mode]
        if cpu:cmd=['nice','-n','10',*cmd]
        with open('stage/'+name,'wb') as log:
            proc=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,env=env)
        subs.append((proc,name))
    results={n:p.wait() for p,n in subs}
    for name,rc in results.items():
        log=Path('stage',name).read_text(errors='replace')
        if rc or ('CPU_ENABLED' if cpu else 'GPU_ENABLED') not in log:
            print(log[-2400:])
            raise RuntimeError(f'{name}: worker exit {rc}, verify Cycles log')
    elapsed=time.monotonic()-start
    os.chdir('stage')
    if motion:
        clips=read('frames/clips.json')
        for rank in range(1,len(devices)):
            require(read(f'frames/rank_{rank}.json')==clips,'sharded lens/pose mismatch')
        expected={n for row in clips for n in row['images']}
        require(expected=={p.name for p in Path('frames').glob('*.png')},'missing motion frames')
    # Keep audit samples comparable without publishing persistent hardware identifiers.
    def label(device):
        return 'CPU' if device=='CPU' else 'cuda-'+str(next(i for i,u in devices if u==device))
    used={u for i,u in devices}
    masked=[]
    for sample in samples:
        rows=[]
        for row in sample:
            fields=[v.strip() for v in row.split(',')]
            if fields[1] in used:
                fields[1]=label(fields[1])
                rows.append(', '.join(fields))
        masked.append(rows)
    dump('compute_'+mode+'.json',dict(host=os.environ['FORMA_RENDER_BACKEND'],devices=[(i,label(u)) for i,u in devices],elapsed=round(elapsed,3),
                                      mode=mode,logs=results,engine='Cycles CPU' if cpu else 'Cycles CUDA',
                                      thread_count=threads,resource_samples=masked))
    files=sorted(str(p) for p in Path('.').rglob('*') if p.is_file() and re.fullmatch(VALID,str(p)))
    if motion:files.remove('scene.blend')
    if mode=='balance':
        files=[s for s in files if 'balance' in s or s=='radiance.npz']
        require('radiance.npz' in files,'no radiometry measured')
    Path('../outputs').write_text(''.join('stage/'+k+'\n' for k in files))
    print('RETURN',len(files),round(elapsed,2))
def connected(script):
    """Retry only a failed renderer handshake, before sending a byte of the job.

    The peer writes a sentinel on stdout before creating any scratch files.
    After acknowledgement the session belongs to one renderer, exactly once.
    """
    import select
    for attempt in range(4):
        proc=subprocess.Popen(command(script),stdin=subprocess.PIPE,stdout=subprocess.PIPE,env=safe_env())
        try:
            readable=select.select([proc.stdout],[],[],18.)[0]
            if not readable:raise TimeoutError('Cycles connection handshake timed out')
            reply=proc.stdout.readline(96)
            if reply==b'FORMA_READY\n':return proc
            if reply:raise ValueError('invalid Cycles handshake')
            code=proc.wait(timeout=6.)
            if code!=255 or attempt==3:raise RuntimeError('Cycles connection failed before upload: '+str(code))
        except BaseException:
            proc.stdin.close();proc.stdout.close()
            if proc.poll() is None:proc.terminate()
            proc.wait()
            raise
        proc.stdin.close();proc.stdout.close()
        print('RECONNECT before upload',attempt+1,flush=True)
        time.sleep(1.5*(attempt+1))

def dispatch(root,mode,obs):
    require(mode in ('movie','sample','smoke','draft','final','balance'),'invalid render mode')
    motion=mode in ('movie','sample')
    # The immutable job checkout supplies only the trusted render adapter and geometry code.
    sources=[(HERE/(s+'.py'),'src/forma/'+s+'.py') for s in
             ['__init__','common','settings','compute','blender','geometry','optics','film','lighting']]
    sources.append((root/'scene.json','stage/scene.json'))
    if mode=='balance':sources.append((root/'lighting_input.json','stage/lighting_input.json'))
    if motion:
        sources.extend((root/k,'stage/'+k) for k in ('scene.blend','scene.usd'))
        sources.extend((obs/k,'stage/full/'+k) for k in ('demo.npz','shots.json'))
    else:
        sources.extend((p,'stage/textures/'+p.name) for p in sorted((root/'textures').glob('*.png')))
    print('HANDOFF',mode,{n:sha(p) for p,n in sources if 'textures/' not in n},flush=True)
    cfg=render_settings()
    script=['bash','-c',WRAP,'--',mode,os.getenv('FORMA_RENDER_ROOT') or str(BASE),cfg['device'],
            str(cfg['gpu']),str(cfg['minimum']),cfg['backend']]
    with tempfile.TemporaryDirectory(prefix='.incoming-',dir=root) as scratch:
        dst=Path(scratch)
        with connected(script) as proc:
            try:
                with proc.stdin, tarfile.open(mode='w|',fileobj=proc.stdin,bufsize=1024*1024) as tf:
                    for p,name in sources:tf.add(p,name)
                total=0;members={}
                with tarfile.open(mode='r|',fileobj=proc.stdout,bufsize=1024*1024) as tf:
                    for entry in tf:
                        name=entry.name.removeprefix('stage/')
                        total+=entry.size
                        require(entry.isfile() and re.fullmatch(VALID,name) and name not in members and total<6*1024**3,'bad return')
                        out=dst/name;out.parent.mkdir(exist_ok=True)
                        with tf.extractfile(entry) as src,out.open('xb') as f:shutil.copyfileobj(src,f,1024*1024)
                        require(out.stat().st_size==entry.size,'truncated result')
                        members[name]=out
                proc.stdout.read()
                require(proc.wait()==0 and 'compute_'+mode+'.json' in members,'failed Cycles computation')
                for name,path in members.items():
                    require(not (root/name).exists(),'output already exists '+name)
                for name,path in members.items():
                    (root/name).parent.mkdir(exist_ok=True)
                    path.replace(root/name)
                print('RETURNED',total,len(members),read(root/('compute_'+mode+'.json')))
            except BaseException:
                proc.stdin.close();proc.stdout.close()
                raise
if __name__=='__main__':
    if sys.argv[1]=='--worker':worker(sys.argv[2])
    else:dispatch(Path(sys.argv[1]).resolve(),sys.argv[2],Path(sys.argv[3]).resolve() if len(sys.argv)>3 else None)
