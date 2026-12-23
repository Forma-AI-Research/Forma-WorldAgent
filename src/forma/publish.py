"""Fail-closed publication of an immutable runtime zip and its matching evidence."""
from pathlib import Path
import os,shutil,sys,hashlib,zipfile,json,html
from .common import read,dump,sha,encode,require,atomic,sha_bytes,stamp,HERE,BASE
from .assembly import summary
from .dynamics import test
from .brain import MODEL
def index(folder):
    return {str(p.relative_to(folder)):sha(p) for p in sorted(folder.rglob('*')) if p.is_file()}
def verify_chain(path):
    tail=''
    count=0
    for i,s in enumerate(path.read_text().splitlines()):
        msg=json.loads(s);h=msg.pop('event_hash')
        require(msg['parent_hash']==tail and h==sha_bytes(encode(msg).encode()) and msg['seq']==i+1,'event chain')
        count+=1;tail=h
    return dict(length=count,digest=tail)
def pack(path,files):
    with zipfile.ZipFile(path,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=4,allowZip64=True) as z:
        for name,p in sorted(files.items()):z.write(p,name)
    with zipfile.ZipFile(path) as z:
        require(z.testzip() is None and sorted(z.namelist())==sorted(files),'archive CRC or membership')
def diagnostic_evidence(src,root,proofs):
    for revision in sorted((src/'revisions').glob('r*')):
        for name in ('blocked.json','feedback.json','visual.json','projection_check.json','versions.json'):
            p=revision/name
            if p.is_file():proofs['corrections/'+revision.name+'/'+name]=p
    for folder,prefix in [(src/'analysis/closeups','analysis/closeups'),(root/'rtx_meter','rtx_meter')]:
        for p in sorted(folder.rglob('*')):
            if p.is_file() and p.suffix in ('.png','.json'):
                proofs[prefix+'/'+p.relative_to(folder).as_posix()]=p

def seal(job,root):
    keys=['scene.usd','scene.json','scene.blend','textures.json','meshes.json','meshes.npz','plan.json','protocol.json']
    if (root/'rtx_transfer.json').is_file():keys.append('rtx_transfer.json')
    parts={k:root/k for k in keys}
    for d in ('textures','source'):
        parts.update({str(p.relative_to(root)):p for p in (root/d).iterdir() if p.is_file()})
    path=root/'scene_runtime.zip';pack(path,parts)
    digests={k:sha(p) for k,p in parts.items()};dump(root/'runtime_manifest.json',digests)
    job.event('archive.sealed',file=path.name,sha256=sha(path),members=len(parts),size=path.stat().st_size)
    return digests

def deliverable(job,root,sc):
    digests=seal(job,root)
    path=root/'scene_runtime.zip'
    clone=root/'migration'/'unpacked';clone.mkdir(parents=True)
    with zipfile.ZipFile(path) as z:z.extractall(clone)
    require(index(clone)==digests,'unpacked copy mismatch')
    job.process('portable_blender',[sys.executable,HERE/'check_blend.py',clone],timeout=700)
    job.process('portable_usd',[sys.executable,'-m','forma.audit',clone],timeout=1300)
    require(read(clone/'blend_check.json')['passed'] and read(clone/'usd_check.json')['passed'],'invalid moved asset')
    folder,report=test(job,clone,sc,'portable')
    require(all(sha(clone/key)==h for key,h in digests.items()),'runtime modified during tests')
    job.event('migration.verified',passed=report['passed'],hashes=len(digests),test_set=read(folder/'test.json')['subset'])
    return folder,report

def inspection_gallery(job,root,info,dest):
    if not info.get('structure'):return
    from .gallery import build
    try:
        build(root,info,dest)
        page=dest/'openings.html'
        if page.is_file():
            info['gallery_sha256']=sha(page)
            job.event('structure.gallery',revision=root.name,sha256=info['gallery_sha256'])
    except (ValueError,KeyError,IndexError,OSError,RuntimeError) as exc:
        job.event('structure.gallery_unavailable',revision=root.name,reason=type(exc).__name__)

def inspection_notes(info):
    lines=[]
    env=info.get('enclosure',{})
    if env.get('required'):
        labels={'left':'Left wall','right':'Right wall','front':'Front wall','back':'Back wall','ceiling':'Ceiling','floor':'Floor'}
        lines+=['## Room boundaries','Each surface was checked for geometry and collision coverage. Only openings supported by the image were excluded.']
        lines+=['- '+labels[k]+' · '+('Passed' if v['passed'] else 'Gap detected') for k,v in env['faces'].items()]
    vis=info.get('visual',{})
    if vis.get('fields'):
        lines+=['','## Major surfaces']
        for k,v in vis['fields'].items():
            lines.append('- '+k+' · '+(str(v['score']) if v['visible'] else 'Not visible in the reference')+' · '+v['evidence'])
    if info.get('structure'):
        lines+=['','## Interior structure and use','These estimates rely on the image and typical construction. Depth samples alone cannot establish storage capacity.']
        if 'gallery_sha256' in info:lines.append('[View closed and open states and colliders](openings.html)')
        for p in info['structure']['hypotheses']:
            access={'yes':'Likely usable for storage','no':'Unlikely to provide storage','uncertain':'Storage capacity uncertain'}
            lines+=['- '+p['module']+' / '+p['parent']+' · '+access.get(p.get('accepts'),'Unknown')+' · '+' · '.join(p[k] for k in ('purpose','construction','space','basis'))]
        for p in vis.get('opened',[]):
            lines+=['- Review '+p['module']+' / '+p['parent']+' · '+p['judgment']]
        if info['structure']['structures']:
            lines+=['','## Structural variants']
            for p in info['structure']['structures']:
                lines+=['- '+p['id']+' / '+p['piece']+' · '+p['basis']+' · '+p['description']]
    return '\n\n'+'\n'.join(lines)+'\n' if lines else ''

def write_report(run,info):
    esc=lambda x:html.escape(str(x))
    sc=info['counts'];u=info['api'];vis=info['visual'];t=info['physical']['checks'];g=t['gravity'];d=t['native'];st=t['stroke']
    summary_text=f"""# Single-image reconstruction report

Revision {info['revision']} of job {info['job']} passed all required checks. Input image: {info['input']['name']}. Model: {u['model']}.

| Check | Result |
| --- | --- |
| Geometry | {sc['parts']} parts, {info['usd']['triangles']:,} triangles, {sc['materials']} materials |
| Physics | {sc['dynamic']} dynamic rigid bodies, {sc['free']} free roots, {sc['hinges']} hinges, {sc['slides']} sliding joints |
| Colliders and textures | {sc['colliders']} collision shapes and {info['blend']['packed']} packed textures checked in a separate process |
| Motion sweep | {info['scan_count']} mechanisms at 181 positions each, {info['positions']} positions in total |
| OpenUSD | {info['usd']['validation_rules']} validation rules, {len(info['usd']['messages'])} issues |
| Settling under gravity | {g['steps']} steps at 120 Hz, peak drift of {g['peak_mm']:.4f} mm and {g['peak_deg']:.4f}°, {g['unique_states']} distinct poses |
| Mouse interaction | {d['picked']}/{d['expected']} ray hits, {d['dragged']} successful drags including {d['boosted']} with increased force |
| Force targets | {t['targets']['unique']} distinct body paths checked after rebinding, {t['targets']['verified_starts']} verified starts, {t['targets']['force_applications']:,} force applications |
| Joint travel | {st['passed']}/{st['tested']} mechanisms met travel thresholds in both directions |
| Passive response | {t['response']['passed']}/{t['response']['tested']} joints met response thresholds |
| Play / Stop | {len(t['timeline'])} cycles with {', '.join(str(a['steps']) for a in t['timeline'])} steps respectively |
| Portability | Retested {', '.join(info['portable_set'])} from a fresh extraction |
| Render review | Visual score of {vis['mean']:.1f}/100, with a separate RTX review |
| Motion | 7 clips with 900 sampled frames |
| Model usage | {u['fresh_calls']} new requests, {u['reused_exact']} identical requests reused, {u['input_tokens']:,} new input tokens, {u['output_tokens']:,} output tokens |
| Runtime | Blender {info['blend']['blender']} and OpenUSD on the controller, simulation on {info['device']} |

## Open the scene

Extract scene_runtime.zip. Open scene.blend in Blender for editing or play scene.usd in Isaac Sim for the full PhysX simulation. Keep the textures folder next to the USD file. Run the generated programs in source only inside the workflow sandbox.

## Visual review

{vis['summary']}

{info['rtx']['summary']}

## Scope and assumptions

A single photo leaves scale, hidden geometry, mass and joint resistance uncertain. Visual scores reflect model judgments. Physical measurements are recorded separately. Collision checks exclude static pairs and shapes on the same rigid body. Sweeps cover declared joints and their opening order. The 30 fps review covers the recorded motions only. Cushions use rigid bodies with fabric surfaces.

"""+'\n'.join('- '+s for s in info['assumptions'])+'\n\n## Traceability\n\nUSD SHA-256: '+info['usd']['usd_sha256']+'. The job directory contains the original events, scripts, model records, simulation poses and repair evidence.\n'
    if info.get('mode')=='fresh':
        summary_text+='\n\n## Fresh reconstruction\n\nReuse of earlier responses and programs was disabled. New requests generated all '+str(info['new_modules'])+' modeling modules. See the usage directory in evidence.zip for request records.\n'
    if info.get('actions_frozen',False):
        summary_text+='\n\n## Interactions and review\n\nObjects can move independently. Supported motions include opening, sliding and seat rotation. Other mechanisms retain their photographed pose on the parent body.'
    if info.get('rounds'):
        summary_text+='\n\n'+ ', '.join('%s reviewed %d times, selected %s'%(r['stage'],len(r['attempts']),r['selected']) for r in info['rounds'])
    if info.get('compact'):
        summary_text+='\n\nThe model used the input image to program geometry, materials, collisions and motion for each group. Objects that support one another can share a program. Each independent object is checked separately using the workflow geometry and physics interfaces.'
        summary_text+='\n\n## Usage and rendering\n\nEstimated API cost $%.4f at standard rates, with a conservative upper bound of $%.4f excluding compute time.\n'%(u['standard_usd'],u['ceiling_usd'])
    if info.get('recovery'):
        record=info['recovery']
        summary_text+='\n\n## Recovery\n\nThe previous job ended with status '+record.get('outcome','FAILED')+'. The workflow matched the photo, modeling contract, program hashes and event chain to recover '+str(len(record['programs']))+' generated programs from job '+record['parent']+' with '+str(len(record.get('edit_evidence',[])))+' appearance edits. Modeling, assembly, export, rendering, visual review and physics checks ran again. Earlier usage is tracked separately.\n'
    if info.get('spring_neutrals'):
        summary_text+='\n\n## Spring calibration\n\nMeasured settling drift determined bounded adjustments to the neutral angles below. Joint ranges, stiffness and torque limits stayed fixed. Settling and interaction were retested.\n\n'
        for name,angle in info['spring_neutrals'].items():summary_text+='- '+name+' at '+str(round(angle,5))+'°\n'
    atomic(run/'REPORT.md',summary_text+inspection_notes(info))
    facts=[('Dynamic bodies',sc['dynamic']),('Joints',sc['joints']),('Peak drift',f"{g['peak_mm']:.3f} mm"),('Visual score',f"{vis['mean']:.1f} / 100")]
    cards=''.join(f'<div><small>{name}</small><strong>{value}</strong></div>' for name,value in facts)
    shots=''.join('<figure><img src="'+x.name+'"/><figcaption>'+esc(x.stem)+'</figcaption></figure>' for x in sorted(run.glob('detail_*.png')))
    rows=''.join('<tr><td>'+esc(a.split('|')[1].strip())+'</td><td>'+esc(a.split('|')[2].strip())+'</td></tr>' for a in summary_text.splitlines() if a.startswith('| ') and not a.startswith(('| ---','| Check |')))
    page="""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Forma · Scene validation</title><style>
*{box-sizing:border-box}body{margin:auto;padding:36px 4% 100px;max-width:1480px;background:#f3f1ec;color:#1c2829;font:16px/1.65 'Microsoft YaHei',sans-serif}
header{display:flex;align-items:center;justify-content:space-between;border-bottom:1px solid #bac1bd;padding:12px 0;color:#325052;letter-spacing:.1em;font:600 13px monospace}
h1{font-size:clamp(28px,4vw,55px);letter-spacing:-.05em;margin:32px 0 10px}h2{font-size:24px;margin:38px 0 14px}p{max-width:1050px}small{display:block;color:#546964}strong{display:block;font-size:clamp(21px,2.5vw,36px)}
.stats,.pair,.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:20px;margin-top:22px}.stats div{border-top:3px solid #32796c;padding:12px 0}.pair{grid-template-columns:1fr 1fr}.grid{grid-template-columns:repeat(auto-fit,minmax(240px,1fr))}
img{display:block;width:100%;max-height:78vh;object-fit:contain}figure{margin:0}figcaption{font-size:13px;padding:8px 0;color:#415652}
a{color:#0c695a;margin-right:2em;font-weight:bold}table{border-collapse:collapse;width:100%}td{border-bottom:1px solid #c9ccc6;padding:11px 5px}td:first-child{width:20%;font-weight:600}
@media(max-width:680px){.pair{grid-template-columns:1fr}.stats{grid-template-columns:1fr 1fr}td:first-child{width:33%}}</style>
<header><span>FORMA / WORLD AGENT</span><span>Checks passed</span></header>
<h1>From one photo to an interactive scene</h1><a href="scene_runtime.zip">Scene and scripts</a><a href="REPORT.md">Full report</a><a href="report.json">Measurements</a>
<div class="stats">"""+cards+'</div><div class="pair"><figure><img src="input.jpg"><figcaption>Input photo</figcaption></figure><figure><img src="reference.png"><figcaption>Blender · Reference view</figcaption></figure></div><p>'+esc(vis['summary'])+'</p><div class="grid">'+shots+'</div><h2>Cross-engine comparison</h2><div class="pair"><figure><img src="rtx_Reference.png"><figcaption>Isaac Sim RTX</figcaption></figure><figure><img src="top.png"><figcaption>Top view with room shell hidden</figcaption></figure></div><p>'+esc(info['rtx']['summary'])+'</p><h2>Validation results</h2><table>'+rows+'</table><p>Scale, hidden geometry and mass are estimates from one image. The model scores visual similarity. See the full report for scope and limitations.</p></html>'
    for extra,label in [('inspection.png','Interiors and reverse views under inspection lighting'),('surface_pairs.png','Surface materials with the input on the left'),('detail_pairs.png','Detail comparison with the photo on the left and render on the right')]:
        if (run/extra).exists():page=page.replace('</html>','<h2>'+label+'</h2><a href="'+extra+'"><img src="'+extra+'"></a></html>')
    if 'gallery_sha256' in info:page=page.replace('<h2>','<p><a href="openings.html">Inspect motion, interiors and colliders</a></p><h2>',1)
    atomic(run/'index.html',page)

def release(work,root,full,portable):
    from PIL import Image
    job=work.job;src=job.root
    sc=read(root/'scene.json');dest=src/'delivery.staging'
    dest.mkdir()
    expected=sha(root/'scene.usd')
    info=dict(job=src.name,revision=root.name,utc=stamp(),api=work.brain.stats(),counts=summary(sc),input=read(src/'input/manifest.json'),
              visual=read(root/'visual.json'),geometry=read(root/'geometry.json'),rtx=read(full/'visual.json'),
              usd=read(root/'usd_check.json'),blend=read(root/'blend_check.json'),physical=read(full/'verified.json'),
              portable=read(portable/'verified.json'),portable_set=read(portable/'test.json')['subset'],
              device=read(full/'transport.json')['device'],runtime_sha256=sha(root/'scene_runtime.zip'),
              protocol=read(root/'protocol.json'),assumptions=work.plan['approximations'],
              recipe_sha256=sha(src/'workflow.json'),event_checkpoint=verify_chain(src/'events.jsonl'))
    info['rounds']=read(src/'review_rounds.json')
    manifest=read(src/'workflow.json')
    info['mode']=manifest.get('mode','standard')
    if manifest['policy'].get('compact'):
        if manifest['policy']['freeze_actions']:
            from .interaction import validate
            criteria=read(src/'analysis/interaction_contract.json')
            contract=read(src/'analysis/contract.json')
            coverage=read(root/'coverage.json')
            locked=read(root/'appearance_lock.json')
            require(locked['contract']==sha(src/'analysis/interaction_contract.json'),'interaction policy drift')
            for name in ('scene.json','plan.json','coverage.json','reference.png','visual.json'):
                require(locked[name]==sha(root/name),'appearance lock drift '+name)
            for m in criteria['groups']:
                require(validate(m,sc['bodies'])==coverage['actions'][m['id']],'action mismatch')
            require(criteria['priorities']==contract['priorities'] and info['visual']['complete'] and coverage['passed'],'incomplete inventory')
            info.update(actions_frozen=True,coverage=coverage)
        info['compact']=True
        info['billing']=read(src/'billing.json')
        info['compute']={mode:read(root/('compute_'+mode+'.json')) for mode in ['final']}
        require(info['billing']['reserved_usd']==0,'unsettled requests')
    info['new_modules']=len({e['label'] for e in work.brain.usage if e['status']=='completed' and e['label'].startswith('author_') and not e.get('recovered_from')})
    if info['mode']=='fresh':
        require(not any(v for k,v in manifest['policy'].items() if k.startswith('recover_')),'cache allowed in fresh job')
        require(info['api']['reused_exact']==0 and not (src/'program_recovery.json').exists(),'unexpected recovery')
        require(info['new_modules']==len(work.plan['modules']),'required fresh authorship')
    elif info['mode']=='resume_exact':
        require(not (src/'program_recovery.json').exists(),'no program replay')
        require({e['label'][7:] for e in work.brain.usage if e['status']=='completed' and e['label'].startswith('author_')}==
                {m['id']for m in work.plan['modules']},'missing current assembly author')
        info['exact_parent']=manifest['exact_parent']
    info['spring_neutrals']={b['id']:b['joint']['neutral_deg'] for b in sc['bodies'] if 'neutral_deg' in (b['joint'] or {})}
    if (src/'program_recovery.json').exists():
        info['recovery']=read(src/'program_recovery.json')
    for k in ['geometry','visual','rtx','usd','blend','physical','portable']:
        require(info[k]['passed'],'incomplete gate '+k)
    require(info['physical']['version']==info['portable']['version']==info['usd']['usd_sha256']==expected,'mixed USD revisions')
    require(info['blend']['sha256']==sha(root/'scene.blend') and info['visual']['candidate_sha256']==sha(root/'reference.png'),'mixed render revisions')
    require(info['physical']['checks']['demo']['trace_sha256']==sha(full/'demo.npz'),'trace version')
    require(info['geometry']['scans']==read(root/'usd_contacts.json')['scans'],'inconsistent motion slice count')
    require(work.brain.usage and all(x['model'].startswith(MODEL) for x in work.brain.usage),'model policy')
    for path,digest in read(root/'runtime_manifest.json').items():require(sha(root/path)==digest,'mutated release asset')
    info['scan_count']=len(info['geometry']['scans']);info['positions']=info['geometry']['tested_samples']
    require(info['positions']==info['scan_count']*181,'sweep density')
    info['status']='PASS'
    for kind in ('structure','surface_check','enclosure','visibility'):
        if (root/(kind+'.json')).exists():info[kind]=read(root/(kind+'.json'))
    for extra in ('inspection.png','surface_pairs.png','detail_pairs.png','detail_pairs.json'):
        if (root/extra).exists():shutil.copyfile(root/extra,dest/extra)
    inspection_gallery(job,root,info,dest)
    if 'event_checkpoint' in info:info['event_checkpoint']=verify_chain(src/'events.jsonl')
    dump(dest/'report.json',info)
    with Image.open(work.photo) as im:
        im.thumbnail((1920,1920),Image.Resampling.LANCZOS)
        im.save(dest/'input.jpg',quality=94,subsampling=0)
    for p in [root/'scene_runtime.zip',root/'reference.png',root/'top.png',
              *sorted(root.glob('detail_*.png')),*sorted(full.glob('rtx_*.png'))]:
        shutil.copyfile(p,dest/p.name)
    proofs={}
    for prefix,folder in [('full',full),('portable',portable)]:
        for p in folder.iterdir():
            if p.suffix in ('.json','.log','.npz'):proofs[prefix+'/'+p.name]=p
    for p in root.glob('*.json'):proofs['assembly/'+p.name]=p
    for p in (src/'analysis').glob('*.json'):proofs['analysis/'+p.name]=p
    for p in (src/'analysis').glob('*.png'):proofs['analysis/'+p.name]=p
    for p in [src/'workflow.json',src/'usage.json',src/'input/manifest.json',src/'events.jsonl']:proofs['run/'+p.name]=p
    for folder in (src/'api').iterdir():
        if (folder/'usage.json').is_file():proofs['usage/'+folder.name+'.json']=folder/'usage.json'
        if (folder/'meter.json').is_file():proofs['meter/'+folder.name+'.json']=folder/'meter.json'
    if info.get('compact'):
        for name in ('review_rounds.json','best_draft.json','best_final.json'):
            if (src/name).is_file():proofs['run/'+name]=src/name
        for p in (root/'focus').glob('*.png'):proofs['focus/'+p.name]=p
        for name in ('billing.json','quality.json'):proofs['run/'+name]=src/name
        for pattern in ('*_blender_balance.log','*_blender_draft.log','*_blender_final.log'):
            for p in (src/'logs').glob(pattern):proofs['compute/'+p.name]=p
    if (src/'program_recovery.json').exists():proofs['run/program_recovery.json']=src/'program_recovery.json'
    for p in (src/'revisions').glob('r*/stability.json'):proofs['corrections/'+p.parent.name+'/stability.json']=p
    diagnostic_evidence(src,root,proofs)
    pack(dest/'evidence.zip',proofs)
    write_report(dest,info)
    report=index(dest)
    dump(dest/'SHA256.json',report)
    require(all(sha(dest/k)==h for k,h in report.items()),'bundle checksum')
    dest.rename(src/'delivery')
    job.event('release.passed',revision=root.name,usd=expected,archive=info['runtime_sha256'],files=len(report))
    return info

def review_delivery(work,root,reports,folders,rounds):
    """Publish a usable, explicitly unapproved build, with its real measurements."""
    from PIL import Image
    job=work.job;src=job.root
    dest=src/'delivery.staging';dest.mkdir()
    expected=sha(root/'scene.usd')
    require(expected==reports['usd']['usd_sha256'],'different USD in report')
    files=read(root/'runtime_manifest.json')
    with zipfile.ZipFile(root/'scene_runtime.zip') as z:
        require(set(z.namelist())==set(files),'runtime contents')
        for name,h in files.items():
            with z.open(name) as f:require(hashlib.file_digest(f,'sha256').hexdigest()==h==sha(root/name),'runtime drift '+name)
    for key in ('pilot','full','migration'):
        if 'version' in reports[key]:require(reports[key]['version']==expected,'mixed simulation evidence')
    failed=[name for name,v in reports.items() if not v['passed']]
    require(failed,'review requires at least one outstanding check')
    info=dict(status='REVIEW',job=src.name,revision=root.name,utc=stamp(),api=work.brain.stats(),
              counts=summary(read(root/'scene.json')),input=read(src/'input/manifest.json'),rounds=rounds,
              unresolved=failed,qualification=reports,runtime_sha256=sha(root/'scene_runtime.zip'),
              protocol=read(root/'protocol.json'),assumptions=work.plan['approximations'],
              geometry=read(root/'geometry.json'),blend=read(root/'blend_check.json'),
              visual=reports['final'],usd=reports['usd'],physical=reports['full'],portable=reports['migration'],
              rtx=reports['rtx'],actions_frozen=work.plan.get('actions_frozen',False))
    require(info['blend']['sha256']==sha(root/'scene.blend'),'different blend')
    if getattr(job,'accelerated',False):
        info.update(compact=True,billing=read(src/'billing.json'),
                    compute={k:read(root/('compute_'+k+'.json')) for k in ('final',) if (root/('compute_'+k+'.json')).exists()})
    for kind in ('structure','surface_check','enclosure','visibility'):
        if (root/(kind+'.json')).exists():info[kind]=read(root/(kind+'.json'))
    for extra in ('inspection.png','surface_pairs.png','detail_pairs.png','detail_pairs.json'):
        if (root/extra).exists():shutil.copyfile(root/extra,dest/extra)
    inspection_gallery(job,root,info,dest)
    if 'event_checkpoint' in info:info['event_checkpoint']=verify_chain(src/'events.jsonl')
    dump(dest/'report.json',info)
    with Image.open(work.photo) as im:
        im.thumbnail((1920,1920),Image.Resampling.LANCZOS)
        im.convert('RGB').save(dest/'input.jpg',quality=94,subsampling=0)
    full=folders.get('full')
    assets=[root/'scene_runtime.zip',root/'reference.png',root/'top.png',*sorted(root.glob('detail_*.png'))]
    if full:assets.extend(sorted(full.glob('rtx_*.png')))
    for p in assets:shutil.copyfile(p,dest/p.name)
    proofs={}
    for key,folder in [('assembly',root),('analysis',src/'analysis'),('run',src),*folders.items()]:
        if key=='pilot' and folder==folders.get('full'):continue
        for file in folder.glob('*.json'):proofs[key+'/'+file.name]=file
        if key in folders:
            for file in folder.glob('*.npz'):proofs[key+'/'+file.name]=file
    for p in (src/'api').glob('*/*.json'):
        if p.name in ('meter.json','usage.json'):proofs[str(p.relative_to(src))]=p
    for p in (root/'focus').glob('*.png'):proofs['focus/'+p.name]=p
    proofs['run/events.jsonl']=job.log
    diagnostic_evidence(src,root,proofs)
    pack(dest/'evidence.zip',proofs)
    title='Review required · '+root.name
    remarks=['# '+title,'The delivery contains failed checks or incomplete evidence.','Check the following items: '+', '.join(failed)+'.',
             'Extract scene_runtime.zip and keep the textures folder next to the scene files.','## Stage selections',
             '| Stage | Attempts | Selected revision | Stage result |','|---|---:|---|---|']
    for entry in rounds:
        remarks.append('| %s | %d | %s | %s |'%(entry['stage'],len(entry['attempts']),entry['selected'],'Passed' if entry['passed'] else 'Review required'))
    remarks+=['## Final revision',info['visual'].get('summary','')]
    for x in info['visual'].get('findings',[]):remarks.append('- '+x['module']+' · '+x['severity']+' · '+x['evidence'])
    for k in failed:
        data=reports[k]
        if data.get('unavailable'):remarks.append(k+' has incomplete evidence. '+data['summary'])
        if data.get('issues'):remarks.append(k+' has %d issues. See report.json for details.'%len(data['issues']))
    atomic(dest/'REPORT.md','\n\n'.join(remarks[:5])+'\n\n'+'\n'.join(remarks[5:])+'\n'+inspection_notes(info))
    page='<!doctype html><html lang="en"><meta charset="utf-8"><title>Scene review required</title><style>body{max-width:1150px;margin:auto;padding:30px;font:16px/1.6 system-ui;color:#213436}img{width:49%}a{margin-right:1em}h1{color:#8a4d08}</style>'
    page+='<h1>'+title+'</h1><p>Items requiring review: '+html.escape(', '.join(failed))+'</p>'
    page+='<a href="scene_runtime.zip">Scene and textures</a><a href="REPORT.md">Review report</a><a href="report.json">Measurements</a><p><img src="input.jpg" alt="Input photo"> <img src="reference.png" alt="Render"></p>'
    if 'gallery_sha256' in info:page+='<p><a href="openings.html">Inspect motion, interiors and colliders</a></p>'
    page+='<p>'+html.escape(info['visual'].get('summary',''))+'</p>'
    for extra,label in [('inspection.png','Interiors and reverse views under inspection lighting'),('surface_pairs.png','Surface materials with the input on the left'),('detail_pairs.png','Detail comparison with the photo on the left and render on the right')]:
        if (dest/extra).exists():page+='<h2>'+label+'</h2><a href="'+extra+'"><img style="width:100%" src="'+extra+'"></a>'
    atomic(dest/'index.html',page+'</html>')
    dump(dest/'SHA256.json',index(dest))
    dest.rename(src/'delivery')
    job.event('release.review',revision=root.name,usd=expected,unresolved=failed)
    return info
