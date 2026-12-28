"""Offline regression on a completed operator-owned run using the current checkout.

Unlike exact replay, changes are measured and the parent verdict is never
reused. No credentials, API requests, manual geometry edits or model reviews.
"""
import argparse,json,os,re,sys,time,uuid,shutil
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def inventory(root):
    from forma.common import sha
    return {f.relative_to(root).as_posix():sha(f) for name in ('src/forma','workers','tools')
            for f in sorted((root/name).rglob('*')) if f.is_file() and f.suffix in {'.py','.cpp','.sh','.ps1','.html'}
            and not set(f.parts).intersection(('__pycache__','kit-state','work','temp','logs'))}

def compare_scene(old,new):
    ids=lambda sc:{b['id']:b for b in sc['bodies']}
    first,second=ids(old),ids(new)
    changed={}
    for k in sorted(set(first)|set(second)):
        a,b=first.get(k),second.get(k)
        fields=[f for f in sorted(set(a)|set(b)) if a.get(f)!=b.get(f)] if a and b else ['membership']
        if fields:changed[k]=fields
    global_fields=[k for k in sorted(set(old)|set(new)) if k!='bodies' and old.get(k)!=new.get(k)]
    return dict(global_fields=global_fields,bodies=changed,
                only_contact_changes=not global_fields and all(set(v)<={'shapes','padded_contact','contact_profile'}
                                                               for v in changed.values()))

def compare_assets(original,root):
    import numpy as np
    from forma.common import read,sha
    with np.load(original/'meshes.npz',allow_pickle=False) as a,np.load(root/'meshes.npz',allow_pickle=False) as b:
        keys=sorted(set(a.files)|set(b.files))
        diff=[k for k in keys if k not in a or k not in b or not np.array_equal(a[k],b[k])]
    def textures(p):
        return {f.name:sha(f) for f in sorted((p/'textures').iterdir()) if f.is_file()}
    a,b=textures(original),textures(root)
    return dict(arrays=len(keys),different_arrays=diff,mesh_index_equal=read(original/'meshes.json')==read(root/'meshes.json'),
                textures=len(b),different_textures=[k for k in sorted(set(a)|set(b)) if a.get(k)!=b.get(k)])

def verified_source(base,run_id):
    from forma.common import read,require,sha
    from verify_run import check
    require(re.fullmatch('[A-Za-z0-9_]+',run_id),'invalid local run ID')
    run=base/'runs'/run_id
    require(run.resolve()==run and (run/'result.json').is_file(),'expected a local completed run')
    result=read(run/'result.json')
    require(result['status'] in ('PASS','REVIEW') and re.fullmatch('r[0-9]+',result['revision']),'no sealed candidate')
    verified=check(run)
    root=run/'revisions'/result['revision']
    manifest=read(root/'runtime_manifest.json')
    for name,digest in manifest.items():
        path=root/name
        require(path.resolve().is_relative_to(root) and sha(path)==digest,'parent changed '+name)
    require(manifest['scene.usd']==result['sha256']==verified['usd'],'mismatched original scene')
    require(read(run/'workflow.json')['sat_binary']==sha(base/'.runtime/sat.so'),'SAT library changed')
    return run,root,verified,manifest

def reconstruct(job,root,original,plan,manifest,photo,register):
    from forma import enclosure
    from forma.common import require,sha,stem,read
    from forma.assembly import execute
    from forma.workshop import enforce,arrange
    programs={}
    (root/'source').mkdir(parents=True,exist_ok=False)
    for m in plan['modules']:
        key=stem(m['id'])
        name='source/'+key+'.py'
        require(key not in programs and sha(original/name)==manifest[name],'bad program '+key)
        shutil.copyfile(original/name,root/name)
        data=execute(job,m,(root/name).read_text('utf8'),plan['room'],job.root/'programs'/key)
        if m['mode']=='shell' and plan.get('enclosure'):
            enclosure.complete(data,plan['room'],plan['enclosure'])
        enforce(plan,m,data)
        programs[key]=data
    from forma import lighting
    old=plan.pop('photometry_fit',None)
    if register and (original/'surface_check.json').is_file():
        from forma.emitter_registration import propose
        from forma.light_observation import halo_gain,dispersed_after_resize
        source=read(original/'scene.json')
        fields=read(original/'surface_check.json')['fields']
        # Observations come only from a verified previous candidate.
        require(read(original/'appearance_lock.json').get('surface_check.json')==sha(original/'surface_check.json'),
                'surface observation integrity')
        from forma.light_observation import core_profile
        from forma.field_review import read_rgb
        spans=fields.get('overhead',{}).get('highlight_strokes',{})
        # Earlier verified runs predate the transverse width measurement.
        # Read both original frames at the surface auditor's resolution.
        wh=(1152,round(1152/source['aspect']))
        lock=read(original/'appearance_lock.json')
        require(lock['reference.png']==sha(original/'reference.png'),'parent reference integrity')
        for k,path in [('photo',photo),('render',original/'reference.png')]:
            if spans.get(k):
                pixels=read_rgb(path,wh)
                for line in spans[k]:line.update(core_profile(pixels,line) or {})
        fit=propose(source,spans)
        if fit and not source.get('emitter_registration'):
            plan['emitter_fit']=fit
            plan['lens_scatter']=dispersed_after_resize(halo_gain(fields,plan.get('lens_scatter',0.)),fit)
    unlit=arrange(plan,programs)
    if old and old['signature']==lighting.signature(unlit):plan['photometry_fit']=old
    elif old:
        require(job.accelerated,'changed reflectance, light or pose requires fresh metering with --render')
        measured=lighting.measure(job,root,unlit,photo)
        plan.update(photometry_fit=measured,exposure=measured['exposure'])
    if plan.get('photometry_fit'):
        from forma.common import dump
        dump(root/'lighting.json',plan['photometry_fit'])
    scene=arrange(plan,programs)
    profiles={b['id']:b['contact_profile'] for b in read(original/'scene.json')['bodies'] if b.get('contact_profile')}
    for b in scene['bodies']:
        if b['id'] in profiles:b['contact_profile']=profiles[b['id']]
    return scene,programs

def main(args=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_id')
    parser.add_argument('--physics',action='store_true',help='Also run pilot, full and unpacked Isaac Sim tests')
    parser.add_argument('--film',action='store_true',help='Render a fresh movie with the verified full trajectory')
    parser.add_argument('--render',action='store_true',help='Use the configured Cycles worker for rendering')
    parser.add_argument('--lighting',action='store_true',help='Register matched light geometry and resample Cycles and RTX power')
    opts=parser.parse_args(args)
    if opts.lighting and not opts.render:parser.error('--lighting requires --render')
    if opts.film and not opts.physics:parser.error('--film requires --physics')
    sys.dont_write_bytecode=True
    sys.path.insert(0,str(ROOT/'src'))
    os.environ.update(FORMA_BASE=str(ROOT),PYTHONPATH=str(ROOT/'src'))
    from forma.settings import load_env, RENDER_VARS
    load_env(RENDER_VARS)
    os.environ.pop('FORMA_TLS_PORT',None)
    import numpy as np
    from forma.common import Job,dump,sha,read,require
    from forma import enclosure,structure,contacts,controller,dynamics,vision,publish,remote,field_review
    from forma.assembly import summary
    from PIL import Image
    started=time.monotonic()
    run,original,parent,manifest=verified_source(ROOT,opts.run_id)
    require(not opts.physics or remote.available(),'simulation worker unavailable')
    dest=ROOT/'runs/revalidations'/(opts.run_id+'_'+uuid.uuid4().hex[:10])
    dest.mkdir(exist_ok=False,parents=True)
    job=Job(dest);job.accelerated=opts.render;job.rtx_meter=opts.lighting and opts.physics
    code=inventory(ROOT)
    dump(dest/'code.json',code)
    job.event('revalidation.start',original=opts.run_id,revision=original.name,parent=parent['usd'],
              options=vars(opts),code=sha(dest/'code.json'),model_requests=0)
    root=dest/'candidate'
    photo=run/'input/reference.png'
    require(sha(photo)==read(run/'input/manifest.json')['decoded'],'decoded input integrity')
    plan=read(original/'plan.json');prior=read(original/'scene.json')
    # Earlier runs tagged only plans and scenes that had a frozen action list.
    for record in (plan,prior):
        if record.pop('interaction',None):record['actions_frozen']=True
    sc,modules=reconstruct(job,root,original,plan,manifest,photo,opts.lighting)
    difference=compare_scene(prior,sc)
    for file,value in [('plan',plan),('scene',sc),('protocol',dynamics.protocol(sc))]:
        dump(root/(file+'.json'),value)
    job.event('revalidation.assembled',programs=len(modules),changed=difference)
    checks={}
    if plan.get('enclosure'):
        report=enclosure.inspect([b for b in sc['bodies'] if b['module']=='shell'],plan['room'],plan['enclosure'])
        checks['enclosure']=report['passed']
        dump(root/'enclosure.json',report)
    vision.render(job,root,sc,'final')
    checks['blend']=read(root/'blend_check.json')['passed']
    assets=compare_assets(original,root)
    job.event('revalidation.assets',compared=assets)
    if difference['only_contact_changes']:
        require(not assets['different_arrays'] and not assets['different_textures'] and assets['mesh_index_equal'],
                'visible data changed in a contact-only comparison')
    proxy=contacts.inspect(sc,None,51);dump(root/'solids.json',proxy)
    geo=contacts.inspect(sc,root,181);dump(root/'geometry.json',geo)
    checks.update(proxy=proxy['passed'],geometry=geo['passed'])
    if plan.get('actions_frozen',False):
        form=structure.inspect(sc,root,plan['modules'],illustrate=True)
        checks['structure']=form['passed']
        field_review.compare(photo,root,sc,plan)
        from forma.local_details import sheet
        from forma.source_details import prepare
        # Diagnostic views only. No change to the source programs or inventory.
        for overview in (True,False):
            prepare(photo,plan['modules'][1:],root/'closeups',inventory=overview)
        sheet(root,photo,read(root/'visibility.json'))
    if not job.rtx_meter and 'rtx_transfer.json' in manifest and difference['only_contact_changes'] and prior==sc:
        shutil.copyfile(original/'rtx_transfer.json',root/'rtx_transfer.json')
    checks['usd']=controller.usd(job,root)['passed']
    if job.rtx_meter and sc.get('actions_frozen',False):checks['rtx_meter']=(root/'rtx_transfer.json').is_file()
    if plan.get('actions_frozen',False):
        publish.inspection_gallery(job,root,dict(structure=form),root)
    target=sha(root/'scene.usd')
    evidence={}
    if opts.physics:
        for stage in ['pilot','full']:
            folder,result=dynamics.test(job,root,sc,stage)
            checks[stage]=result['passed'] and result['version']==target
            evidence[stage]=str(folder.relative_to(root))
        if (folder/'rtx.json').exists():
            imgs=read(folder/'rtx.json')
            checks['rtx_frames']=bool(imgs) and all(r['passed'] and sha(folder/r['file'])==r['sha256'] for r in imgs)
        else:checks['rtx_frames']=False
        moved,verified=publish.deliverable(job,root,sc)
        evidence['portable']=str(moved.relative_to(root))
        checks['portable']=verified['passed'] and verified['version']==target
        if opts.film:
            checks['film']=False
            trace=result['checks'].get('demo',{}).get('trace_sha256')
            if trace and sha(folder/'demo.npz')==trace:
                from forma.video import movie
                video=movie(job,root,folder)
                checks['film']=video['passed'] and video['source']==trace
    else:publish.seal(job,root)
    def luma(path):
        with Image.open(path) as im:return np.asarray(im.convert('RGB').resize((640,round(640/sc['aspect'])),Image.Resampling.BOX),float)
    ref=luma(photo)
    image_paths={'input':photo,'old_cycles':original/'reference.png','cycles':root/'reference.png'}
    if opts.physics and checks['rtx_frames']:
        image_paths['rtx']=folder/'rtx_Reference.png'
        if (original/'full/rtx_Reference.png').exists():image_paths['old_rtx']=original/'full/rtx_Reference.png'
    metrics={}
    for name,path in image_paths.items():
        image=luma(path)
        metrics[name]=dict(sha256=sha(path),rgb_mae=float(abs(image-ref).mean()),
                           luma_p50=float(np.median(image@[.2126,.7152,.0722])))
    require(code==inventory(ROOT),'checkout changed while running')
    require(target==sha(root/'scene.usd'),'output changed')
    require(all(sha(original/n)==h for n,h in manifest.items()),'source data changed')
    require(all(sha(root/n)==h for n,h in read(root/'runtime_manifest.json').items()),'runtime data changed')
    require(all(not json.loads(row)['event'].startswith('api.') for row in job.log.read_text().splitlines()),'unexpected request')
    rec=dict(source=opts.run_id,parent_status=parent['outcome'],source_revision=original.name,
             original_sha256=parent['usd'],output_sha256=target,code_sha256=sha(dest/'code.json'),evidence=evidence,
             difference=difference,assets=assets,counts=summary(sc),programs=len(modules),checks=checks,
             requested_checks_passed=all(checks.values()),original_unchanged=True,model_requests=0,
             review='NOT_RERUN',metrics=metrics,elapsed_s=round(time.monotonic()-started,3),
             runtime_sha256=sha(root/'scene_runtime.zip'),directory=str(root))
    job.event('revalidation.end',requested_checks=checks,version=target,model_requests=0)
    rec['events']=publish.verify_chain(job.log)
    dump(dest/'revalidation.json',rec)
    print(json.dumps(rec,indent=2))
    return int(not rec['requested_checks_passed'])

if __name__=='__main__':sys.exit(main())
