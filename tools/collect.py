"""Client-side verified copy of a terminal delivery. No input into an active run."""
import sys,subprocess,hashlib,json,zipfile,re,shutil,os,tempfile,tarfile
from pathlib import Path
import shlex
SERVER=os.getenv('FORMA_CONTROLLER_HOST','')
ROOT=os.getenv('FORMA_CONTROLLER_ROOT','').rstrip('/')+'/runs/'
def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def require(x,s):
    if not x:raise ValueError(s)
def unpack(stream,root):
    """Write only regular result and delivery files from the pinned SSH server."""
    budget=8*1024**3
    (root/'delivery').mkdir()
    seen=set()
    with tarfile.open(fileobj=stream,mode='r|',bufsize=256*1024) as tar:
        for member in tar:
            name=member.name
            if member.isdir() and name.rstrip('/')=='delivery':continue
            require(member.isfile() and 0<=member.size<=budget,'unsupported delivery entry')
            require(name=='result.json' or bool(re.fullmatch(r'delivery/[A-Za-z0-9_][A-Za-z0-9_.-]*',name)),'invalid file name')
            require(name not in seen and len(seen)<2048,'duplicate or excessive number of entries')
            seen.add(name)
            budget-=member.size
            with tar.extractfile(member) as inp,(root/name).open('xb') as outfile:
                shutil.copyfileobj(inp,outfile,length=1024*1024)
            require((root/name).stat().st_size==member.size,'incomplete '+name)
    require('result.json' in seen and 'delivery/SHA256.json' in seen,'missing delivery evidence')
def fetch(job,work):
    require(re.fullmatch(r'[a-zA-Z0-9_]{1,47}_\d{8}_\d{6}_[0-9a-f]{6}',job),'expected a full job id')
    require(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_.-]*',SERVER) and ROOT.startswith('/') and ROOT!='/runs/','configure the controller SSH alias and project directory')
    command='cd '+shlex.quote(ROOT+job)+' && exec tar -cf - result.json delivery'
    with subprocess.Popen(['ssh','-T','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ConnectTimeout=45','-o','ServerAliveInterval=20',SERVER,command],
          stdin=subprocess.DEVNULL,stdout=subprocess.PIPE) as proc:
        try:
            unpack(proc.stdout,work)
            while proc.stdout.read(1024*1024):pass
            require(proc.wait(timeout=60)==0,'delivery transfer interrupted')
        except BaseException:
            proc.kill()
            raise
def collect(job,dest):
    require(re.fullmatch(r'[a-zA-Z0-9_]{1,47}_\d{8}_\d{6}_[0-9a-f]{6}',job),'expected a full job id')
    dest=dest.resolve();dest.mkdir(parents=True,exist_ok=True)
    jobdir=dest/job;require(not jobdir.exists(),'select an empty destination')
    with tempfile.TemporaryDirectory(dir=dest,prefix='.fwa-') as scratch:
        work=Path(scratch)
        fetch(job,work)
        result=json.loads((work/'result.json').read_text(encoding='utf8'))
        require(result['status'] in ('PASS','REVIEW') and result['delivery']==ROOT+job+'/delivery','job is not accepted or is unrelated')
        p=work/'delivery'
        manifest=json.loads((p/'SHA256.json').read_text(encoding='utf8'))
        require(set(manifest)=={x.name for x in p.iterdir() if x.name!='SHA256.json'},'file set changed')
        for name,h in manifest.items():
            require(re.fullmatch(r'[A-Za-z0-9_.-]+',name) and digest(p/name)==h,'digest mismatch')
        info=json.loads((p/'report.json').read_text(encoding='utf8'))
        require(info['job']==job and info['status']==result['status'] and info['revision']==result['revision'],'report mismatch')
        require(info['runtime_sha256']==manifest['scene_runtime.zip'],'wrong release archive')
        with zipfile.ZipFile(p/'scene_runtime.zip') as z:
            for i in z.infolist():
                require(re.fullmatch(r'(textures/|source/)?[A-Za-z0-9_.-]+',i.filename) and '..' not in i.filename,'insecure member')
            z.extractall(p/'scene')
        require(digest(p/'scene/scene.usd')==result['sha256'],'USD digest')
        require(digest(p/'scene/scene.blend')==info['blend']['sha256'],'Blender digest')
        with zipfile.ZipFile(p/'evidence.zip') as z:require(z.testzip() is None,'evidence CRC')
        shutil.copyfile(work/'result.json',p/'result.json')
        p.rename(jobdir)
    print(json.dumps(dict(status=result['status'],folder=str(jobdir),preview=str(jobdir/'index.html'),usd=result['sha256'],files=len(manifest)),ensure_ascii=False))
if __name__=='__main__':
    collect(sys.argv[1],Path(sys.argv[2]) if len(sys.argv)>2 else Path.cwd()/'results')
