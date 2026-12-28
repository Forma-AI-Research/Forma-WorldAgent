"""Rebuild an accepted checkout from API-generated programs, without a new model request.
Accepts a previously completed, trusted server job ID, never the in-progress job.
"""
import argparse,os,re,sys,shutil,hashlib,json,uuid,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def guard(x,msg):
    if not x:raise ValueError(msg)
def load(f):return json.loads(f.read_text('utf8'))
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('id')
    parser.add_argument('--physics',action='store_true',help='Also run the RTX verification pipeline on the regenerated USD')
    opts=parser.parse_args()
    guard(re.fullmatch(r'[A-Za-z0-9_]+',opts.id),'job ID required')
    src=ROOT/'runs'/opts.id
    guard((src/'result.json').is_file() and load(src/'result.json')['status']=='PASS','replay requires a finished, accepted job')
    from verify_run import check
    result=check(src)
    # Only use the checked version from the operator-owned installation.
    sys.path.insert(0,str(src/'workflow/src'))
    os.environ['FORMA_BASE']=str(ROOT)
    os.environ['PYTHONPATH']=str(src/'workflow/src')
    os.environ.pop('FORMA_TLS_PORT',None)
    sys.dont_write_bytecode=True
    from forma.common import Job,read,dump,sha,HERE,require
    from forma.workshop import enforce,arrange
    from forma.assembly import execute,summary
    from forma.contacts import inspect
    from forma.vision import render
    from forma.dynamics import test
    import numpy as np
    manifest=read(src/'workflow.json')
    require(manifest['sat_binary']==sha(ROOT/'.runtime/sat.so'),'SAT binary differs')
    if opts.physics:require(sha(ROOT/'workers/isaac.py')==manifest['files']['workers/isaac.py'],'Isaac worker differs')
    original=src/'revisions'/result['revision']
    fg=read(original/'scene.json')
    plan=read(original/'plan.json')
    job=Job(ROOT/'runs'/'replays'/(opts.id+'_'+uuid.uuid4().hex[:8]))
    root=job.root/'candidate';records={}
    job.event('replay.start',original=opts.id,revision=result['revision'])
    for m in plan['modules']:
        k=m['id']
        data=execute(job,m,(original/'source'/(k+'.py')).read_text(),plan['room'],job.root/'programs'/k)
        if k=='shell' and plan.get('enclosure'):
            from forma.enclosure import complete
            complete(data,plan['room'],plan['enclosure'])
        enforce(plan,m,data);records[k]=data
    sc=arrange(plan,records)
    # The only allowed solver-profile overrides are numeric settings already
    # stored on the accepted output, never vertex, pose or collider substitutions.
    for current,prev in zip(sc['bodies'],fg['bodies']):
        if prev.get('contact_profile'):current['contact_profile']=prev['contact_profile']
    require(sc==fg,'regenerated scene data differs')
    dump(root/'scene.json',sc)
    render(job,root,sc,'final')
    check_geo=inspect(sc,root,181)
    dump(root/'geometry.json',check_geo);require(check_geo['passed'],'new geometry failed')
    with np.load(original/'meshes.npz',allow_pickle=False) as a,np.load(root/'meshes.npz',allow_pickle=False) as b:
        require(set(a.files)==set(b.files) and all(np.array_equal(a[n],b[n]) for n in a.files),'mesh, faces, UV or normals differ')
    if (original/'rtx_transfer.json').is_file():
        require(read(original/'runtime_manifest.json').get('rtx_transfer.json')==sha(original/'rtx_transfer.json'),'unverified transfer')
        shutil.copyfile(original/'rtx_transfer.json',root/'rtx_transfer.json')
    job.process('usd',[sys.executable,'-m','forma.usd',root])
    job.process('usd_readback',[sys.executable,'-m','forma.audit',root],timeout=2100)
    require(read(root/'usd_check.json')['passed'],'USD readback')
    report=dict(data_equal=True,mesh_arrays_equal=True,counts=summary(sc),
             bytes_equal_usd=sha(original/'scene.usd')==sha(root/'scene.usd'),
             texture_hashes_equal=read(original/'textures.json')==read(root/'textures.json'),
             original_sha256=sha(original/'scene.usd'),replayed_sha256=sha(root/'scene.usd'),
             directory=str(root),model_requests=0,simulation='NOT_RUN')
    require(report['texture_hashes_equal'],'texture mismatch')
    if opts.physics:
        _,physics=test(job,root,sc,'full')
        report['simulation']='PASS' if physics['passed'] else 'FAIL'
    dump(job.root/'replay.json',report);job.event('replay.end',**report)
    print(json.dumps(report,indent=2))
    return int(report['simulation']=='FAIL')
if __name__=='__main__':sys.exit(main())
