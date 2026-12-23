#!/usr/bin/env python3
"""Snapshot the workflow and launch a detached reconstruction job."""
import sys,os,time,json,uuid,shutil,hashlib,subprocess,datetime,platform,re
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from forma.settings import MODEL_VARS, RENDER_VARS, load_env, credential, model_settings, render_settings

def digest(path):
    with path.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()
def policy_for_run(original,fresh):
    policy=dict(original)
    if fresh:
        for key in ('recover_exact_generation','recover_programs_after_outage','recover_source_after_budget'):
            policy[key]=False
    return policy
def compact_policy(skip_action_freeze=False,brief=''):
    if not isinstance(skip_action_freeze,bool):raise ValueError('expected a boolean for skip_action_freeze')
    if len(brief)>1800:raise ValueError('brief too long')
    if skip_action_freeze and brief:raise ValueError('--brief requires the action inventory')
    return dict(compact=True,authoring='object_programs_v1',light_meter=True,
                freeze_actions=not skip_action_freeze,brief=brief)

def launch(photo,fresh=False,compact=False,skip_action_freeze=False,brief='',resume_exact=None,ensure_dispatcher=False):
    os.umask(0o077)
    if not compact and (skip_action_freeze or brief):raise ValueError('use --compact for interaction policies')
    if resume_exact and (not compact or fresh):raise ValueError('use --resume-exact only with --compact and without --fresh')
    bounds=compact_policy(skip_action_freeze,brief) if compact else {}
    load_env(MODEL_VARS | RENDER_VARS, ROOT)
    _, model, response_model, _ = model_settings()
    if model == 'unconfigured':
        raise ValueError('Set FORMA_MODEL before launching a job')
    credential()
    renderer=render_settings()
    photo=Path(photo).expanduser().resolve(strict=True)
    if photo.suffix.lower() not in ('.jpg','.jpeg','.png','.webp','.tif','.tiff'):raise ValueError('select one photo')
    if ensure_dispatcher:
        # Validate the input first. Never submit a job without a ready simulation queue.
        if not photo.is_file():
            raise ValueError('select one photo file')
        control = ROOT/'isaac_sim/control.py'
        env = {k:v for k,v in os.environ.items() if k not in MODEL_VARS}
        result = subprocess.run([sys.executable, '-B', control, 'ensure'], cwd=ROOT, env=env)
        if result.returncode:
            raise SystemExit('Simulation dispatcher unavailable. No job was submitted.')
    now=datetime.datetime.now(datetime.timezone.utc).astimezone(datetime.timezone(datetime.timedelta(hours=8)))
    name=(re.sub('[^a-zA-Z0-9_]+','_',photo.stem)[:40] or 'scene')+'_'+now.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:6]
    d=ROOT/'runs'/name
    checkout=d/'workflow';checkout.mkdir(parents=True,exist_ok=False)
    # Each job runs its own snapshot so later edits cannot change a running scene.
    files={}
    for pat in ['src/forma/*.py','src/forma/*.cpp','workers/*.py','tools/*.py','tools/*.html','tools/*.sh','tools/*.ps1','tests/*.py','*.lock','policy.json','README.md','docs/*.md']:
        for src in sorted(ROOT.glob(pat)):
            if not src.is_file() or src.is_symlink():continue
            rel=str(src.relative_to(ROOT))
            dst=checkout/rel;dst.parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(src,dst);dst.chmod(0o400)
            files[rel]=digest(dst)
    fresh=fresh or compact
    policy=policy_for_run(json.loads((checkout/'policy.json').read_text()),fresh)
    if compact:
        policy.update(bounds)
    if not (ROOT/'.runtime/sat.so').exists():raise RuntimeError('missing native SAT plugin')
    data=dict(job=name,created=now.isoformat(),model=model,response_model=response_model,policy=policy,files=files,mode='fresh' if fresh else 'standard',
              input_sha256=digest(photo),sat_binary=digest(ROOT/'.runtime/sat.so'),projection_binary=digest(ROOT/'.runtime/project.so'))
    if compact:
        data['renderer']=renderer
        data['compute_host']=renderer['backend']
    if resume_exact:
        # Check every parent before allowing reuse of individual model responses.
        sources={};key=resume_exact;digest_expected=None
        while key:
            if not re.fullmatch(r'[a-zA-Z0-9_]+',key) or key in sources:raise ValueError('invalid prior job')
            prev=ROOT/'runs'/key
            source=json.loads((prev/'workflow.json').read_text())
            end=json.loads((prev/'result.json').read_text())
            resumed=source['mode']=='resume_exact'
            if (prev.is_symlink() or end['status']!='FAILED' or source['mode'] not in ('fresh','resume_exact')
                or source.get('model')!=model or source.get('response_model')!=response_model
                or source['job']!=key or source['input_sha256']!=data['input_sha256']
                or (digest_expected and end['events']['digest']!=digest_expected)
                or source['policy']!=dict(policy,recover_exact_generation=resumed)):
                raise ValueError('not an eligible failed attempt')
            sources[key]=end['events']['digest']
            digest_expected=source['parent_digest'] if resumed else None
            key=source['exact_parent'] if resumed else None
        data.update(mode='resume_exact',exact_parent=resume_exact,parent_digest=sources[resume_exact],exact_sources=sources)
        policy['recover_exact_generation']=True
    (d/'workflow.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    env={k:v for k,v in os.environ.items() if k in ('HOME','PATH','USER','LANG','LD_LIBRARY_PATH','TMPDIR','OMP_NUM_THREADS',
                     'OPENBLAS_NUM_THREADS','SSH_AUTH_SOCK','FORMA_TLS_PORT','PYTHONNOUSERSITE')}
    env.update({k:os.environ[k] for k in MODEL_VARS | RENDER_VARS if k in os.environ})
    env.update(NUMPY_MADVISE_HUGEPAGE='0',PXR_WORK_THREAD_LIMIT='12',MALLOC_ARENA_MAX='6')
    env.update(PYTHONPATH=str(checkout/'src'),PYTHONNOUSERSITE='1',PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',FORMA_BASE=str(ROOT))
    args=[sys.executable,'-u','-m','forma.controller',d,photo]
    with (d/'console.log').open('xb') as stream:
        p=subprocess.Popen(args,env=env,cwd=d,stdin=subprocess.DEVNULL,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
    (d/'process.json').write_text(json.dumps(dict(pid=p.pid),indent=2))
    print(json.dumps(dict(job=name,path=str(d),pid=p.pid),indent=2))
    return name
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(description='Start a detached autonomous job from one photograph')
    p.add_argument('photo',help='Path to the input photograph')
    p.add_argument('--fresh',action='store_true',help='disable all previous model replies, source recovery and material or camera reuse')
    p.add_argument('--compact',action='store_true',help='generate one program per object and render with the configured Cycles backend')
    p.add_argument('--skip-action-freeze',action='store_true',help='author objects directly without locking actions or scheduling dependent assemblies')
    p.add_argument('--brief',default='',help='visible priorities and any declared assumptions')
    p.add_argument('--resume-exact',help='reuse only verified responses matching a failed job and identical request digest')
    p.add_argument('--ensure-dispatcher',action='store_true',help=argparse.SUPPRESS)
    p.add_argument('--live',action='store_true',help='watch this job in a local browser')
    args=p.parse_args()
    job=launch(args.photo,args.fresh,args.compact,args.skip_action_freeze,args.brief,args.resume_exact,ensure_dispatcher=args.ensure_dispatcher)
    if args.live:
        from live import serve
        try:
            serve(job=job)
        except OSError as exc:
            print(f'Monitor unavailable ({exc}). The job was submitted. '
                  'Run python tools/live.py --port 8766 to reconnect.', file=sys.stderr)
