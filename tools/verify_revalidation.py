"""Read-only verification of an offline revalidation and optional local bundle.

This verifies provenance and measured results. It cannot grant a new visual
verdict. Run from the project root, using a trusted local revalidation ID.
"""
import argparse,hashlib,json,re,sys,tempfile,zipfile
from pathlib import Path
from verify_run import sha,read,digest,need

BASE=Path(__file__).resolve().parents[1]

def local(root,key):
    path=root/key
    need(not Path(key).is_absolute() and '..' not in Path(key).parts and
         path.resolve()==path and path.is_relative_to(root) and path.is_file(),'invalid member '+str(key))
    return path

def chain(d,proof):
    previous=''
    events=[]
    for i,line in enumerate(local(d,'events.jsonl').read_text('utf8').splitlines(),1):
        row=json.loads(line)
        h=row.pop('event_hash')
        need(row['seq']==i and row['parent_hash']==previous and digest(row)==h,'broken event chain')
        need(not row['event'].startswith('api.'),'unexpected model request')
        previous=h
        events.append(row)
    need(proof['events']==dict(length=len(events),digest=previous),'event receipt')
    a,b=events[0],events[-1]
    need(a['event']=='revalidation.start' and b['event']=='revalidation.end','unfinished revalidation')
    need(a['code']==proof['code_sha256']==sha(local(d,'code.json')),'code manifest')
    need(a['parent']==proof['original_sha256'] and a['original']==proof['source'] and
         a['revision']==proof['source_revision'],'source version')
    need(b['version']==proof['output_sha256'] and b['requested_checks']==proof['checks'],'result version')
    need(proof['review']=='NOT_RERUN' and proof['model_requests']==a['model_requests']==b['model_requests']==0,
         'review or API attribution')
    return events

def runtime(c,output,record):
    need(sha(local(c,'scene.usd'))==output,'USD digest')
    manifest=read(local(c,'runtime_manifest.json'))
    need(manifest.get('scene.usd')==output,'runtime identity')
    archive=local(c,'scene_runtime.zip')
    need(sha(archive)==record['runtime_sha256'],'runtime archive changed')
    with zipfile.ZipFile(archive) as z:
        need(sorted(z.namelist())==sorted(manifest),'runtime membership')
        for key,value in manifest.items():
            with z.open(key) as item:
                need(hashlib.file_digest(item,'sha256').hexdigest()==value==sha(local(c,key)),key)
    return manifest

def check(d):
    proof=read(local(d,'revalidation.json'))
    events=chain(d,proof)
    output=proof['output_sha256'];c=d/'candidate'
    need(c.resolve()==c,'invalid candidate')
    manifest=runtime(c,output,proof)
    def verify_asset(key,record):
        need(sha(local(c,key))==record['sha256'],key+' changed')
    need(any(e['event']=='archive.sealed' and e['sha256']==proof['runtime_sha256'] for e in events),
         'runtime not in ledger')
    for e in events:
        if e['event']=='structure.gallery':verify_asset('openings.html',e)
    verify_asset('scene.blend',read(c/'blend_check.json'))
    for m in (c/'closeups').rglob('*.json'):
        verify_asset(m.with_suffix('.png').relative_to(c).as_posix(),read(local(c,m.relative_to(c))))
    if (c/'detail_pairs.json').is_file():verify_asset('detail_pairs.png',read(local(c,'detail_pairs.json')))
    for key,val in read(c/'render.json').items():
        if key.endswith('.png'):verify_asset(key,val)
    need(read(c/'usd_check.json')['usd_sha256']==output,'USD test identity')
    checks=proof['checks']
    derived={}
    for label,name in [('enclosure','enclosure'),('blend','blend_check'),('proxy','solids'),
                       ('geometry','geometry'),('structure','structure'),('usd','usd_check')]:
        if label in ('enclosure','structure') and not (c/(name+'.json')).is_file():continue
        derived[label]=read(local(c,name+'.json'))['passed']
    flags=events[0]['options']
    scene=read(c/'scene.json')
    if flags['physics'] and flags['lighting'] and scene.get('actions_frozen','interaction' in scene):
        derived['rtx_meter']='rtx_transfer.json' in manifest
    if 'rtx_transfer.json' in manifest:
        fit=read(c/'rtx_transfer.json')
        need(fit['scene']==manifest['scene.json'] and fit['mesh_index']==manifest['meshes.json'],'meter stage')
        if (c/'rtx_meter').is_dir():
            need(fit['target']==sha(c/'reference.png') and len(fit['bracket'])==5,'meter reference')
            for row in fit['bracket']:verify_asset('rtx_meter/'+row['file'],row)
    if flags['physics']:
        folders={'pilot':'pilot','full':'full','portable':'migration/unpacked/portable'}
        need(proof['evidence']==folders,'unexpected test paths')
        for mode,path in folders.items():
            data=read(local(c,path+'/verified.json'))
            need(data['mode']==mode and data['version']==output,mode+' USD')
            need(read(local(c,path+'/result.json'))['sha256']==output,mode+' worker input')
            derived[mode]=bool(data['passed'])
        rtx=c/'full/rtx.json'
        views=read(rtx) if rtx.is_file() else []
        for row in views:verify_asset('full/'+row['file'],row)
        derived['rtx_frames']=bool(views) and all(r['passed'] for r in views)
        if flags['film']:
            derived['film']=False
            if (c/'film.json').is_file():
                film=read(c/'film.json')
                verify_asset('motion.mp4',film)
                trace=read(c/'full/verified.json')['checks']['demo']['trace_sha256']
                need(film['source']==sha(local(c,'full/demo.npz'))==trace,'motion source')
                derived['film']=bool(film['passed'])
        for key,h in manifest.items():need(sha(local(c,'migration/unpacked/'+key))==h,'portable '+key)
    for k,v in [('cycles','reference.png'),('rtx','full/rtx_Reference.png')]:
        if k in proof['metrics']:verify_asset(v,proof['metrics'][k])
    need(checks==derived and all(derived.values())==proof['requested_checks_passed'],'test status')
    for label in ('source','source_revision'):need(re.fullmatch('[A-Za-z0-9_]+',proof[label]),'source ID')
    root=d.parent.parent/proof['source']
    need(root.resolve()==root,'source location')
    p=root/'revisions'/proof['source_revision']
    outcome=read(local(root,'result.json'))
    need(p.resolve()==p and outcome['sha256']==proof['original_sha256'] and
         outcome['status']==proof['parent_status'] and outcome['revision']==proof['source_revision'],'original job')
    original=read(local(p,'runtime_manifest.json'))
    need(original['scene.usd']==proof['original_sha256'] and proof['original_unchanged'],'original USD')
    for name,h in original.items():need(sha(local(p,name))==h,'source changed '+name)
    source=lambda m:{k:v for k,v in m.items() if k.startswith('source/')}
    need(source(manifest)==source(original) and len(source(manifest))==proof['programs'],'authored programs')
    return proof

def bundle(d,proof,destination):
    """Only export generated assets and diagnostic data. No API directories or environment."""
    c=d/'candidate'
    reports={k:local(d,k) for k in ('code.json','events.jsonl','revalidation.json')}
    media={'scene_runtime.zip':local(c,'scene_runtime.zip')}
    for p in c.iterdir():
        if p.is_file() and p.suffix in ('.png','.html','.mp4'):media[p.name]=local(c,p.name)
        if p.suffix=='.json':reports['assembly/'+p.name]=local(c,p.name)
    for key,folder in [('closeups','closeups'),('rtx_meter','rtx_meter'),*proof['evidence'].items()]:
        for p in (c/folder).rglob('*'):
            if not p.is_file() or p.suffix not in ('.json','.npz','.png'):continue
            q=local(c,p.relative_to(c))
            name=key+'/'+p.relative_to(c/folder).as_posix()
            reports[name]=q
            if p.suffix=='.png' and key=='full':media[p.name]=q
            if p.suffix=='.png' and key in ('closeups','rtx_meter'):media[name]=q
    for p in (d/'logs').glob('*.log'):
        if any(tag in p.name for tag in ('blender_', 'render_motion')):reports['compute/'+p.name]=local(d,'logs/'+p.name)
    destination=destination.resolve()
    need(not destination.exists() and not destination.is_relative_to(d),'choose new file outside measured run')
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        archive=Path(tmp)/'evidence.zip'
        with zipfile.ZipFile(archive,'x',zipfile.ZIP_DEFLATED,compresslevel=3) as z:
            for name,p in sorted(reports.items()):z.write(p,name)
        with zipfile.ZipFile(archive) as z:need(z.testzip() is None,'evidence CRC')
        media.update({'evidence.zip':archive,'revalidation.json':d/'revalidation.json'})
        with zipfile.ZipFile(destination,'x',zipfile.ZIP_STORED) as z:
            for name,p in sorted(media.items()):z.write(p,name)
        with zipfile.ZipFile(destination) as z:need(z.testzip() is None and len(z.namelist())==len(media),'bundle CRC')
    return dict(file=destination.name,bytes=destination.stat().st_size,sha256=sha(destination))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('id')
    parser.add_argument('--pack',type=Path)
    args=parser.parse_args()
    need(re.fullmatch('[A-Za-z0-9_]+',args.id),'invalid ID')
    d=BASE/'runs/revalidations'/args.id
    need(d.resolve()==d,'invalid revalidation path')
    proof=check(d)
    summary={k:proof[k] for k in ('source','output_sha256','checks','requested_checks_passed','review','model_requests')}
    if args.pack:summary['bundle']=bundle(d,proof,args.pack)
    print(json.dumps(summary,indent=2))
    return 0 if summary['requested_checks_passed'] else 1

if __name__=='__main__':sys.exit(main())
