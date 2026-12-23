"""Immutable evidence transport to the operator's Isaac Sim workstation."""
import os,time,uuid,zipfile,shutil,re,hashlib
from pathlib import Path
from .common import BASE,read,dump,atomic,encode,sha,require,Job
Q=BASE/'.runtime/queue'
def available():
    try:
        state=read(Q/'heartbeat.json')
        return time.time()-state['utc']<70 and state['worker']==sha(BASE/'workers/isaac.py')
    except Exception:return False
def request(root,output,mode,job,config=None,timeout=3000):
    require(mode in ['pilot','full','portable','meter'],'bad test mode')
    key=uuid.uuid4().hex;folder=Q/key
    folder.mkdir(mode=0o700,parents=True)
    textures={str(p.relative_to(root)):sha(p) for p in sorted((root/'textures').glob('*.png'))}
    cfg=dict(config or {})
    cfg.update(mode=mode,sha256=sha(root/'scene.usd'),worker=sha(BASE/'workers/isaac.py'),textures=textures)
    output.mkdir(parents=True,exist_ok=False)
    dump(output/'test.json',cfg)
    archive=folder/'request.zip'
    with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
        for name in ['scene.usd','scene.json',*textures]:z.write(root/name,name)
        z.write(output/'test.json','test.json')
    request_sha=sha(archive)
    job.event('isaac.send',job=key,mode=mode,sha256=cfg['sha256'],request=request_sha,worker=cfg['worker'],size=archive.stat().st_size)
    atomic(folder/'ready',request_sha)
    t=time.monotonic();tick=0
    reply=folder/'reply.zip'
    while not reply.is_file():
        elapsed=time.monotonic()-t
        if elapsed>timeout:
            atomic(folder/'cancelled','expired')
            raise TimeoutError('No complete Isaac evidence for '+key)
        if elapsed>=tick:
            job.event('isaac.wait',job=key,mode=mode,alive=available(),elapsed=round(elapsed))
            tick+=90
        time.sleep(2)
    with zipfile.ZipFile(reply) as z:
        require(sum(i.file_size for i in z.infolist())<1024**3,'oversized observation set')
        for item in z.infolist():
            require(re.fullmatch(r'[A-Za-z0-9_]+\.(log|png|npz|json)',item.filename),'bad result filename')
            with z.open(item) as src,(output/item.filename).open('xb') as f:shutil.copyfileobj(src,f)
    meta=read(output/'transport.json')
    job.event('isaac.receive',job=key,mode=mode,response=sha(reply),status=meta['rc'],elapsed=round(time.monotonic()-t,2),device=meta['device'])
    require(meta['job']==key and meta['received']==request_sha and meta['worker']==cfg['worker'],'foreign Isaac run')
    require(meta['rc']==0 and (output/'result.json').is_file() and not (output/'error.json').exists(),'failed Isaac process: '+str(meta.get('error','inspect sim.log')))
    info=read(output/'result.json')
    require(info['status']=='DONE' and info['sha256']==cfg['sha256'] and info['worker_sha256']==cfg['worker'] and info['mode']==mode,
            'partial or stale report')
    return info
