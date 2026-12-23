"""Run one digest-locked test script in a private working directory."""
import base64,hashlib,json,io,os,re,sys,tempfile,time,subprocess,zipfile,shutil,zlib
from pathlib import Path
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def check(condition,message):
 if not condition:raise ValueError(message)
def digest(data):return hashlib.sha256(data).hexdigest()
def load(p):return json.loads(p.read_bytes())
def main():
 started=time.monotonic()
 identity,job,expected,worker,uuid,image,launcher,index=sys.argv[1:]
 check(re.fullmatch('[a-f0-9]{32}',job) and re.fullmatch(r'local|worker-[0-9]+',identity),'bad job')
 check(re.fullmatch('GPU-[a-f0-9-]{36}',uuid),'invalid GPU')
 visible=subprocess.check_output(['nvidia-smi','--query-gpu=uuid,name','--format=csv,noheader'],text=True,timeout=12).strip().splitlines()
 check(any(uuid in row and 'RTX' in row for row in visible),'GPU binding mismatch')
 with tempfile.TemporaryDirectory(prefix='forma-isaac-') as directory:
  evaluate(Path(directory),identity,job,expected,worker,uuid,image,launcher,index,started)

def evaluate(root,identity,job,expected,worker,uuid,image,launcher,index,started):
 out=root/'observations';out.mkdir()
 n=int(sys.stdin.buffer.readline(16))
 check(500<n<1024**2,'worker size')
 script=root/'isaac.py';script.write_bytes(sys.stdin.buffer.read(n))
 check(sha(script)==worker,'worker digest')
 body=sys.stdin.buffer.read(768*1024**2)
 check(digest(body)==expected,'archive transfer')
 with zipfile.ZipFile(io.BytesIO(body))as z:
  check(sum(i.file_size for i in z.infolist())<2300*1024**2,'oversized stage')
  for item in z.infolist():
   check(re.fullmatch(r'scene\.(usd|json)|test\.json|textures/[A-Za-z][A-Za-z0-9_]{0,88}\.png',item.filename),'unexpected input')
   dest=root/item.filename;dest.parent.mkdir(exist_ok=True)
   with dest.open('xb')as dst,z.open(item)as src:shutil.copyfileobj(src,dst)
 del body
 cfg=load(root/'test.json')
 check(sha(root/'scene.usd')==cfg['sha256'] and cfg['worker']==worker,'hash lock')
 check(cfg['mode'] in ('full','portable','pilot','meter'),'unknown mode')
 for item in cfg.get('views',[]):check(re.fullmatch(r'Reference|Detail\d\d',item),'camera id')
 for name,h in cfg['textures'].items():
  check(re.fullmatch(r'textures/[A-Za-z0-9_]+\.png',name) and sha(root/name)==h,'texture digest')
 meta=dict(job=job,received=expected,worker=worker,scene=cfg['sha256'],rc=-1,
           device=identity+' | RTX',host=identity,gpu=index,image=image,mode=cfg['mode'])
 env=os.environ.copy()
 env.update(FORMA_TEST_ROOT=str(root),FORMA_ACTIVE_GPU=index,PYTHONNOUSERSITE='1',PYTHONUTF8='1',OMNI_KIT_DISABLE_TELEMETRY='1')
 # Drain outstanding Kit events at shutdown. Keep worker checks and return status unchanged.
 bootstrap=root/'linux_start.py'
 bootstrap.write_text('''import runpy,time,sys
from isaacsim import SimulationApp
close=SimulationApp.close
def finish(self,*args,**kw):
    if not getattr(self,"_forma_drained",False):
        self._forma_drained=True
        deadline=time.monotonic()+3.0
        while time.monotonic()<deadline:
            self.update()
            time.sleep(.05)
    return close(self,*args,**kw)
SimulationApp.close=finish
script=sys.argv.pop()
sys.argv[0]=script
runpy.run_path(script,run_name="__main__")
''')
 meta['bootstrap']=sha(bootstrap)
 t=time.monotonic()
 try:
  with (out/'sim.log').open('wb')as f:
   child=subprocess.run([launcher,str(bootstrap),str(script)],env=env,cwd=Path(launcher).parent,stdin=subprocess.DEVNULL,
                        stdout=f,stderr=subprocess.STDOUT,timeout=2400)
  meta['rc']=child.returncode
  if not (out/'result.json').is_file():meta['error']='Isaac did not emit a result'
 except Exception as e:meta['error']=repr(e)[:420]
 meta.update(wall_s=round(time.monotonic()-t,3),container_s=round(time.monotonic()-started,3))
 (out/'transport.json').write_text(json.dumps(meta,indent=2))
 with zipfile.ZipFile(root/'pack.zip','w',zipfile.ZIP_DEFLATED,compresslevel=3)as z:
  for f in sorted(out.iterdir()):
   if f.is_file() and re.fullmatch(r'[A-Za-z0-9_]+\.(png|npz|json|log)',f.name):z.write(f,f.name)
 with (root/'pack.zip').open('rb')as stream:shutil.copyfileobj(stream,sys.stdout.buffer)
if __name__=='__main__':main()
