"""Independent read-only verifier for a finished run. Does not call the model."""
from pathlib import Path
import json,os,sys,hashlib,zipfile
ROOT=Path(__file__).resolve().parents[1]
def need(flag,msg):
    if not flag:raise ValueError(msg)
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def read(p):return json.loads(p.read_text(encoding='utf8'))
def digest(obj):return hashlib.sha256(json.dumps(obj,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def check_recovery(path,events,workflow):
    def origin(name):
        p=(path.parent/name).resolve()
        need(p.is_relative_to(path.parent.resolve()) and not p.is_relative_to(path.resolve()),'invalid recovery path')
        return p
    def chain(root,expected):
        lines=[json.loads(s) for s in (root/'events.jsonl').read_text().splitlines()]
        tail=''
        for i,x in enumerate(lines,1):
            h=x.pop('event_hash')
            need(x['seq']==i and x['parent_hash']==tail and digest(x)==h,'invalid origin ledger')
            tail=h
        need(len(lines)==expected['length'] and tail==expected['digest'] and lines[-1]['event']=='job.end','prior job')
        need(sha(root/'workflow.json')==lines[0]['workflow'],'origin manifest')
        need(read(root/'workflow.json')['input_sha256']==workflow['input_sha256'],'origin photo')
        return lines
    prior={}
    for row in events:
        if row['event']!='api.recovered':continue
        folder=origin(row['prior']);root=folder.parents[1]
        if root not in prior:prior[root]=chain(root,read(root/'result.json')['events'])
        past=read(folder/'usage.json')
        if workflow.get('mode')=='resume_exact':
            sources=workflow['exact_sources']
            need(sources[workflow['exact_parent']]==workflow['parent_digest'] and sources[root.name]==read(root/'result.json')['events']['digest'],'wrong parent')
            need(prior[root][-1]['status']=='FAILED' and read(root/'workflow.json')['mode'] in ('fresh','resume_exact'),'not a failed parent')
            need(sha(folder/'meter.json')==past['meter_sha256'],'origin meter')
            label=row['stage']
            need(past['label']==label and (label in ('survey','layout','projection_review','inventory_detail','independent_details','place_missing','visual_critique') or label.startswith(('author_','rewrite_','edit_'))),'invalid recovery type')
        need(not past.get('recovered_from') and past['status']=='completed','non-original response')
        need(past['model']==workflow['model'],'prior model')
        n=past['id']
        old_start=next(e for e in prior[root] if e['event']=='api.start' and e['id']==n)
        old_end=next(e for e in prior[root] if e['event']=='api.end' and e['id']==n)
        need(old_start['request_sha256']==row['request_sha256']==read(folder/'request.json')['request_sha256'],'recovery request')
        current=path/'api'/('%04d_%s'%(row['id'],row['stage']))
        need(sha(current/'result.txt')==sha(folder/'result.txt')==old_end['result_sha256'],'recovered result')
        need(old_end['response_id']==read(current/'usage.json')['response_id']==past['response_id'],'recovered response ID')
    rows=[e for e in events if e['event']=='programs.recovered']
    note=path/'program_recovery.json'
    if not rows:
        need(not note.exists(),'untracked program recovery')
        return 0
    need(len(rows)==1 and rows[0]['provenance']==sha(note),'program provenance')
    info=read(note);root=origin(info['parent'])
    past=chain(root,info['events'])
    need(past[-1]['status']==info.get('outcome','FAILED') and past[-1]['status'] in ('HOLD','FAILED') and past[-1]['type']==info['reason'],'recovery reason')
    for edit in info.get('edit_evidence',[]):
        p=root/('program_recovery.json' if edit['source']=='previous' else edit['source'])
        need(p.resolve().is_relative_to(root) and sha(p)==edit['sha256'],'appearance record')
        if edit['source']=='previous':
            need(any(e.get('provenance')==edit['sha256'] for e in past),'appearance lineage')
        else:
            need(past[edit['event']-1]['event']=='vision.rework','unapplied adjustment')
            need(any(e.get('result_sha256')==edit['sha256'] for e in past),'appearance source')
    need(info['contract']==sha(root/'analysis/contract.json')==sha(path/'analysis/contract.json'),'recovery contract')
    need(info['photo']==workflow['input_sha256'],'recovery input')
    need(len(info['programs'])==rows[0]['count'],'recovered module count')
    for k,v in info['programs'].items():
        e=past[v['accepted_at']-1];src=origin(v['origin'])
        need(e['event']=='module.accepted' and e['module']==k and src.is_relative_to(root),'program receipt')
        need(v['sha256']==e['sha256']==sha(src)==sha(root/'revisions'/info['revision']/'source'/(k+'.py')),'prior source')
        need(v['sha256']==sha(path/'programs'/k/'v001/input/build.py'),'first compilation')
    return len(info['programs'])
def cold_proof(path,events,workflow):
    """Validate that each programmed module was newly authored in this job."""
    if workflow.get('mode') not in ('fresh','resume_exact'):return None
    resumed=workflow['mode']=='resume_exact'
    keys=('recover_exact_generation','recover_programs_after_outage','recover_source_after_budget')
    need(all(workflow['policy'].get(k) is (resumed and k==keys[0]) for k in keys),'unexpected recovery policy')
    need(not any(e['event']=='programs.recovered' for e in events),'stored programs')
    if not resumed:need(not any(e['event']=='api.recovered' or e.get('recovered_from') for e in events),'prior state in fresh job')
    recovered={e['id']:e['prior'] for e in events if e['event']=='api.recovered'}
    need(recovered=={e['id']:e['recovered_from']for e in events if e['event']=='api.end' and e.get('recovered_from')},'receipt lineage')
    stages={e['label']:e for e in events if e['event']=='api.end' and e['status']=='completed'}
    need(all(e.get('response_id') and e.get('model')==workflow['model'] for e in stages.values()),'unauthenticated generation')
    if events[-1]['status']!='PASS':return dict(cold_start=not resumed,resumed_exact=resumed,replayed=len(recovered))
    expected={m['id'] for m in read(path/'analysis/contract.json')['modules']}
    for k in ('survey','layout','projection_review','visual_critique','visual_final','isaac_review'):
        need(k in stages,'missing direct stage '+k)
    authors={name[7:] for name in stages if name.startswith('author_')}
    need(authors==expected,'missing direct authorship')
    for k in sorted(expected):
        first=min(e['seq'] for e in events if e['event']=='module.candidate' and e['module']==k)
        need(stages['author_'+k]['seq']<first,'module source ordering')
    proof=dict(cold_start=not resumed,resumed_exact=resumed,replayed=len(recovered),authored_modules=len(authors),fresh_stages=sorted(stages))
    if workflow['policy'].get('authoring')=='object_programs_v1':
        contract=read(path/'analysis/contract.json')
        scene=read(path/'revisions'/events[-1]['revision']/'scene.json')
        need(contract.get('method')=='object_programs_v1','unexpected authoring path')
        need(not any(p.endswith(('/recipes.py','/catalog.py')) for p in workflow['files']),'prefab sources')
        roots=0
        for m in contract['modules']:
            k=m['id'];author=stages['author_'+k]
            need(m['open_program'] and 'family' not in m,'catalog input')
            folder=path/'api'/('%04d_%s'%(author['id'],author['label']))
            code=(folder/'result.txt').read_text(encoding='utf8').strip()
            if code.startswith('~~~') or code.startswith(chr(96)*3):
                code='\n'.join(code.splitlines()[1:-1])
            raw=path/'programs'/k/'v001/input/build.py'
            need(raw.read_text(encoding='utf8')==code.strip()+'\n','first source not the original model program '+k)
            need(read(folder/'request.json')['images'],'image evidence missing '+k)
            bodies={b['id']:b for b in scene['bodies'] if b['module']==k}
            need(bodies and all(b['vis'] for b in bodies.values()),'missing geometry '+k)
            for field in ('loose','installed'):
                for name in m[field]:
                    b=bodies[k+'_'+name]
                    need(not b['joint'] and bool(b['mass'])==(field=='loose') and b['shapes'],'missing physical identity')
                    roots+=1
            joints=[b['joint'] for b in bodies.values() if b['joint']]
            need(sum(x['test']=='stroke' for x in joints)>=m['min_strokes'],'missing stroke')
            for kind in ('hinge','slide'):
                need(sum(x['type']==kind for x in joints)>=m['min_'+kind+'s'],'missing joint')
        proof.update(verified_original_programs=len(authors),verified_named_roots=roots)
    if workflow['policy'].get('freeze_actions',any(e['event']=='interaction.frozen' for e in events)):
        need('inventory_detail' in stages,'missing detailed inventory')
        verify_action_contract(path,events,scene,contract,workflow['policy'])
        proof['actions_frozen']=True
    return proof

def verify_action_contract(path,events,scene,contract,policy):
    folder=path/'revisions'/events[-1]['revision']
    agreed=path/'analysis/interaction_contract.json'
    stamp=read(folder/'appearance_lock.json')
    need(stamp['contract']==sha(agreed)==next(e['sha256'] for e in events if e['event']=='interaction.frozen'),'interaction drift')
    for k in ('scene.json','reference.png','coverage.json','visual.json','plan.json'):
        need(stamp[k]==sha(folder/k),'appearance drift '+k)
    need(any(e['event']=='appearance.locked' and e['final'] and e['revision']==folder.name and
             e['sha256']==sha(folder/'appearance_lock.json') for e in events),'unlocked result')
    need(any(e['event']=='gate.pass' and e.get('gate')=='pilot' and e.get('revision')==folder.name for e in events),'production pilot missing')
    checks=read(folder/'coverage.json')
    visual=read(folder/'visual.json')
    scores=visual['scores']
    need(sum(scores.values())>=85*len(scores) and min(scores['materials'],scores['lighting'])>=80 and
         visual['complete'] and not visual['missing'] and not any(e['severity']!='minor' for e in visual['findings']),'visual checks with frozen actions')
    if 'fields' in visual:
        need(sum(scores.values())>=86*len(scores) and min(scores['materials'],scores['lighting'])>=85 and
             not visual['below_target'] and visual['passed'],'surface assessment')
    need(checks['passed'],'incomplete inventory')
    sections={m['id']:m for m in read(agreed)['groups']}
    need(set(sections)=={m['id'] for m in contract['modules']},'contract owners')
    for m in contract['modules']:
        key=m['id'];prefix=key+'_'
        need(all(m[k]==v for k,v in sections[key].items()),'changed motion plan')
        js={b['id']:b['joint'] for b in scene['bodies'] if b['module']==key and b['joint']}
        need(len(js)==len(m['actions'])==checks['actions'][key],'unexpected actions')
        for a in m['actions']:
            j=js[prefix+a['child']]
            need(j['parent']==prefix+a['parent'] and j['type']==a['type'] and j['test']==a['test']
                 and j['requires']==[prefix+n for n in a['requires']],'interaction identity')
    sys.path.insert(0,str(ROOT/'src'))
    try:from forma.alignment import measure
    finally:sys.path.pop(0)
    plan=read(folder/'plan.json')
    need(plan['camera']==scene['camera'] and measure(plan,scene)==checks['projections'],'projection measurements')

def check_rounds(path,events,workflow,result,info):
    stages=['geometry','draft','final','usd','pilot','full','rtx','migration']
    ledger=read(path/'review_rounds.json')
    choices=[e for e in events if e['event']=='review.selected']
    for event in events:
        if event['event'] not in ('feedback.measured','placement.traced'):continue
        folder=path/'revisions'/event['revision']
        name='blocked.json' if event['event']=='placement.traced' else 'feedback.json'
        need(sha(folder/name)==event['sha256'],'diagnostic evidence drift '+name)
        if name=='feedback.json':
            record=read(folder/name)
            need(record['revision']==event['revision'] and len(record['effects'])==event['checked'],'effect count')
            if record['effects']:
                parent=read(path/'revisions'/record['parent']/name)
                for key,row in record['effects'].items():
                    need(parent['observations'][key]['measured']==row['before'],'incorrect rework baseline')
                    need(row['reported_again']==(key in record['observations']),'incorrect recurrence')
                    if row['reported_again']:
                        need(record['observations'][key]['measured']==row['after'],'incorrect effect')
    need(ledger==info['rounds'] and [e['stage'] for e in ledger]==stages and len(choices)==len(stages),'round ledger')
    for row,choice in zip(ledger,choices):
        k=row['stage']
        need(1<=len(row['attempts'])==choice['attempts']<=row['limit']==workflow['policy']['review_limits'][k],'round count '+k)
        scores=[{s:e[s] for s in ('revision','score','passed')} for e in events if e['event']=='review.scored' and e['stage']==k]
        need(scores==[e for e in row['attempts'] if e['revision']],'round scores '+k)
        best=max(scores,key=lambda e:e['score'])
        need(k==choice['stage'] and row['selected']==choice['selected']==best['revision'] and
             row['passed']==choice['passed']==best['passed'],'best selection '+k)
    rev=path/'revisions'/result['revision']
    need(ledger[-1]['selected']==rev.name,'wrong final selection')
    checks=read(rev/'qualification.json')
    need(set(checks)==set(stages)-{'draft'},'incomplete checks ledger')
    failed=sorted(k for k,e in checks.items() if not e['passed'])
    need((result['status']=='PASS')==(not failed),'qualification mismatch')
    if failed:
        need(checks==info['qualification'] and sorted(info['unresolved'])==failed,'unreported issues')
    for k,h in read(rev/'appearance_lock.json').items():
        target=rev/k if k!='contract' else path/'analysis/interaction_contract.json'
        need(sha(target)==h,'unlocked delivery '+k)
    need(sha(rev/'scene.blend')==info['blend']['sha256'] and sha(rev/'scene.usd')==result['sha256']==info['usd']['usd_sha256'],'delivery assets')
    need(sha(rev/'reference.png')==info['visual']['candidate_sha256'],'render mismatch')
    for key in ('enclosure','structure','surface_check','visibility'):
        f=rev/(key+'.json')
        if f.is_file():
            need(read(f)==info.get(key),'changed report '+key)
            if key=='enclosure':need(not checks['geometry']['passed'] or info[key]['passed'],'unresolved room boundary')
            if key=='structure':need(not checks['geometry']['passed'] or info[key]['passed'],'unresolved branch')
    if 'gallery_sha256' in info:
        view=path/'delivery'/'openings.html'
        need(view.is_file() and sha(view)==info['gallery_sha256'],'changed preview gallery')
        need(any(e['event']=='structure.gallery' and e['revision']==rev.name and
                 e['sha256']==info['gallery_sha256'] for e in events),'gallery identity')
    for pic in ('inspection.png','surface_pairs.png','detail_pairs.png','detail_pairs.json'):
        if (rev/pic).is_file():need(sha(rev/pic)==sha(path/'delivery'/pic),'diagnostic image mismatch')
    for k in ('pilot','full','migration'):
        if 'version' in checks[k]:need(checks[k]['version']==result['sha256'],'foreign simulation '+k)
    return {'unresolved':failed,'selected_stages':len(ledger)}

def check_compact(path,events,workflow,result,report):
    """Re-price individual meters independently of the generation process."""
    import re
    policy=workflow['policy']
    need(workflow['mode']in ('fresh','resume_exact') and workflow['compute_host']==workflow['renderer']['backend'] and workflow['compute_host'] in ('local','ssh'),'compact mode')
    need(events[-1]['seconds']==result['seconds'],'wall time mismatch')
    if 'wall_limit' in policy:need(result['seconds']<policy['wall_limit'],'historical time cap')
    bill=read(path/'billing.json')
    need(not bill['active'] and report['billing']==bill,'unsettled reservations')
    actual=0;upper=sum(bill['ambiguous'].values())
    counters=dict(input_tokens=0,cached_tokens=0,output_tokens=0,reasoning_tokens=0)
    for e in events:
        if e['event']!='api.end':continue
        if e.get('recovered_from'):
            need(workflow['mode']=='resume_exact' and all(e[k]==0 for k in (*counters,'standard_usd','ceiling_usd')),'recovery double charge')
            continue
        p=path/'api'/('%04d_%s'%(e['id'],e['label']))/'meter.json'
        need(sha(p)==e['meter_sha256'],'raw usage meter')
        m=read(p);i=m['input_tokens'];o=m['output_tokens']
        hit=m.get('input_tokens_details') or {}
        c=hit.get('cached_tokens',0) or 0
        w=hit.get('cache_write_tokens')
        if w is None:w=i-c
        r=(m.get('output_tokens_details') or {}).get('reasoning_tokens',0) or 0
        need(0<=w<=i-c<=i<=272000 and 0<=r<=o,'meter range')
        for k,n in zip(counters,(i,c,o,r)):
            need(e[k]==n,'raw meter mismatch '+k)
            counters[k]+=n
        actual+=80*i-76*c+20*w+400*o
        upper+=100*i+400*o
    for k,v in {**counters,'standard_usd':actual/1e7,'ceiling_usd':upper/1e7}.items():
        need(result['api'][k]==report['api'][k]==read(path/'usage.json')[k]==v,'usage total '+k)
    need(actual/1e7==bill['standard_usd'] and upper/1e7==bill['ceiling_usd'],'API metering')
    if 'api_limit_usd' in policy:need(upper/1e7<=policy['api_limit_usd'],'historical price cap')
    tasks=[]
    for e in events:
        if e['event']!='tool.start' or e['name'] not in ('blender_balance','blender_draft','blender_final'):continue
        log=(path/e['log']).read_text(errors='replace')
        roots=re.findall(r'^COMPUTE_TMP (/tmp/forma-render-\w{12})$',log,re.M)
        need(len(roots)==1 and 'CLEANED '+roots[0] in log,'render cleanup missing')
        tasks.append(roots[0])
    need(len(tasks)>=3 and len(set(tasks))==len(tasks),'temporary directory reuse')
    if policy.get('light_meter'):
        sys.path.insert(0,str(ROOT/'src'))
        try:from forma.lighting import apply
        finally:sys.path.pop(0)
        read_fit=read
        recorded=[e for e in events if e['event']=='light.measured']
        root=path/'revisions'/result['revision']
        final_fit=read_fit(root/'lighting.json')
        need(bool(recorded) and read_fit(root/'plan.json')['photometry_fit']==final_fit,'missing calibrated lighting')
        for e in recorded:
            area=path/'revisions'/e['revision']
            ref=read_fit(area/'lighting.json')
            need(sha(area/'lighting.json')==e['sha256'] and sha(area/'meter/radiance.npz')==ref['measurement'],'photometry trace')
        need(any(read_fit(path/'revisions'/e['revision']/'lighting.json')['measurement']==final_fit['measurement'] for e in recorded),'orphaned photometry')
        source=next(path/'revisions'/e['revision']/'meter' for e in reversed(recorded)
                    if read_fit(path/'revisions'/e['revision']/'lighting.json')['measurement']==final_fit['measurement'])
        raw=read_fit(source/'scene.json')
        apply(raw,final_fit)
        out=read_fit(root/'scene.json')
        need(all(out[k]==raw[k] for k in ('exposure','lights','sky_gain','sky_color','photometry_sha256')),'illumination not in scene')
        need({m['name']:m['emission_gain'] for m in out['palette'] if 'emission_gain' in m}==
             {m['name']:m['emission_gain'] for m in raw['palette'] if 'emission_gain' in m},'emission mismatch')
    for mode in ('final',):
        meta=report['compute'][mode]
        need(meta['engine'] in ('Cycles CPU','Cycles CUDA') and meta['host']==workflow['compute_host'] and meta['devices']
             and len(meta['logs'])==len(meta['devices']) and not any(meta['logs'].values()),'compute evidence')
        selection=workflow['renderer']
        if selection['device']!='auto':
            need(meta['engine']==('Cycles CPU' if selection['device']=='cpu' else 'Cycles CUDA'),'render backend changed')
        for index,device in meta['devices']:
            need((device=='CPU')==(meta['engine']=='Cycles CPU'),'unexpected execution backend')
            if device=='CPU':continue
            need(index==selection['gpu'] and len(meta['resource_samples'])>=3,'GPU selection')
            for sample in meta['resource_samples'][-3:]:
                row=next([v.strip() for v in s.split(',')] for s in sample if s.split(',')[1].strip()==device)
                need(int(row[0])==index and int(row[3])>=selection['minimum'] and int(row[4])<8,'non-idle renderer')
    return dict(estimated_usd=actual/1e7,upper_usd=upper/1e7,seconds=result['seconds'],
                cleaned_render_tasks=len(tasks),unresolved_usd=bill['unresolved_usd'])
def check(path):
    result=read(path/'result.json')
    workflow=read(path/'workflow.json')
    for name,h in workflow['files'].items():need(sha(path/'workflow'/name)==h,name)
    manifest=read(path/'input/manifest.json')
    need(sha(path/manifest['original'])==manifest['sha256']==workflow['input_sha256'],'photograph changed')
    events=[json.loads(t) for t in (path/'events.jsonl').read_text().splitlines()]
    calls={};tools={};tail='';errors=0
    unsent=[];uncertain=[]
    for ind,r in enumerate(events,1):
        h=r.pop('event_hash')
        need(r['seq']==ind and r['parent_hash']==tail and h==digest(r),'event '+str(ind))
        tail=h
        if r['event']=='api.start':
            folder=path/'api'/('%04d_%s'%(r['id'],r['stage']))
            req=read(folder/'request.json')
            need(req['request_sha256']==r['request_sha256'],'request ID')
            need(req['model']==r['model']==workflow['model'],'model mismatch')
            for m in req['images']:need(sha(path/m['file'])==m['sha256'],'API input changed '+str(m['file']))
            calls[r['id']]=folder
        elif r['event'] in ('api.unsent','api.indeterminate'):
            folder=calls.pop(r['id'])
            need(not any((folder/f).exists() for f in ('usage.json','meter.json','result.txt')),'contradictory transport evidence')
            if r['event']=='api.indeterminate' or r.get('attempt',1)>1:
                uncertain.append(r['id'])
            else:unsent.append(r['id'])
        elif r['event']=='api.end':
            folder=calls.pop(r['id'])
            need(sha(folder/'result.txt')==r['result_sha256'],'model output digest')
            usage=read(folder/'usage.json')
            need(all(r[k]==v for k,v in usage.items()) and usage['model']==workflow['model'],'wrong receipt')
        elif r['event']=='tool.start':tools[r['name']]=r['log']
        elif r['event']=='tool.end':
            p=path/tools.pop(r['name'])
            need(sha(p)==r['log_sha256'] and p.stat().st_size==r['bytes'],'log '+p.name)
            errors+=int(r['exit']!=0)
    need(len(events)==result['events']['length'] and tail==result['events']['digest'],'event head')
    need(events[0]['workflow']==sha(path/'workflow.json'),'frozen workflow')
    need(events[-1]['event']=='job.end' and events[-1]['status']==result['status'],'result mismatch')
    n_codes=check_recovery(path,events,workflow)
    summary=dict(recovered_programs=n_codes,job=path.name,outcome=result['status'],events=len(events),terminal_record=events[-1]['event'],failed_tools_including_rework=errors,
                 api_receipts=sum(i['event']=='api.end' for i in events),unanswered_calls=list(calls),open_tools=list(tools))
    if unsent:summary['not_submitted']=unsent
    if uncertain:summary['indeterminate']=uncertain
    if workflow['policy'].get('compact') and (unsent or uncertain):
        bill=read(path/'billing.json')
        ambiguous={int(k.split('.')[0]) for k in bill['ambiguous']}
        need(not ambiguous.intersection(unsent) and set(uncertain)<=ambiguous,'receipt vs transport accounting')
    check_cold=cold_proof(path,events,workflow)
    if check_cold:summary.update(check_cold)
    if result['status'] not in ('PASS','REVIEW'):
        need(not (path/'delivery').exists(),'incomplete run has a delivery')
        return summary
    need(not calls and not tools,'unfinished tasks')
    d=path/'delivery';rev=path/'revisions'/result['revision']
    for name,h in read(d/'SHA256.json').items():need(sha(d/name)==h,'delivery checksum '+name)
    info=read(d/'report.json')
    if workflow['policy'].get('compact'):
        summary.update(check_compact(path,events,workflow,result,info))
    need(info['api']['calls']==summary['api_receipts'] and info['status']==result['status'],'summary')
    if 'review_limits' in workflow['policy']:summary.update(check_rounds(path,events,workflow,result,info))
    if 'review_limits' in workflow['policy']:
        ledger=read(rev/'qualification.json')
        if 'version' in ledger['pilot']:
            folders=[f for f in rev.glob('full*') if (f/'pilot_verified.json').is_file()
                     and (f/'verified.json').is_file() and read(f/'verified.json')==ledger['full']]
            need(len(folders)==1,'missing or ambiguous simulation')
            paired=folders[0]
            need(read(paired/'pilot_verified.json')==ledger['pilot'] and read(paired/'verified.json')==ledger['full'],'simulation split')
            need(any(e['event']=='simulation.shared' and e['revision']==rev.name and
                     e['version']==result['sha256'] and e['proof']==sha(paired/'pilot_verified.json') for e in events),'shared simulation record')
        if (rev/'appearance_reuse.json').exists():
            sys.path.insert(0,str(ROOT/'src'))
            try:from forma.incremental_review import verify_reuse
            finally:sys.path.pop(0)
            verify_reuse(rev,read(rev/'appearance_reuse.json'))
    if result['status']=='REVIEW':
        need(bool(summary.get('unresolved')),'missing outstanding issues')
        need(sha(d/'scene_runtime.zip')==info['runtime_sha256'],'archive changed')
        with zipfile.ZipFile(d/'scene_runtime.zip') as z:
            members=read(rev/'runtime_manifest.json')
            need(sorted(members)==sorted(z.namelist()),'archive membership')
            for k,h in members.items():
                with z.open(k) as f:need(hashlib.file_digest(f,'sha256').hexdigest()==h==sha(rev/k),'changed '+k)
        with zipfile.ZipFile(d/'evidence.zip') as z:need(z.testzip() is None,'evidence CRC')
        summary.update(revision=rev.name,files=len(members),usd=result['sha256'],digest=tail,delivery=str(d))
        return summary
    need(sha(rev/'scene.usd')==info['usd']['usd_sha256']==info['physical']['version']==info['portable']['version']==result['sha256'],'inconsistent candidate')
    need(all(info[k]['passed'] for k in ['geometry','visual','rtx','physical','portable','usd','blend']),'failed gate')
    full=next(f.parent for f in sorted(rev.glob('full*/verified.json')) if read(f)['passed'])
    need(sha(full/'demo.npz')==info['physical']['checks']['demo']['trace_sha256'],'trace')
    if 'targets' in info['physical']['checks']:
        actors={b['id']:'/World/Objects/'+b['id'] for b in read(rev/'scene.json')['bodies'] if b['mass']>0}
        portable=next(p.parent for p in sorted((rev/'migration/unpacked').glob('portable*/verified.json')) if read(p)['passed'])
        for stage,check in [(full,info['physical']),(portable,info['portable'])]:
            binding=read(stage/'target_binding.json')
            need(binding['version']==result['sha256'] and binding['paths']==actors,'target coverage')
            t=check['checks']['targets']
            need(binding['unique']==len(actors)==t['unique'] and t['verified_starts']==binding['verified_starts']>0,'actor bindings')
            need(sum(binding['force_calls'].values())==t['force_applications'],'physical loads')
            if check['checks']['stroke']['tested'] or check['checks']['response']['tested']:
                need(t['force_applications']>0,'no forces applied')
    need(sha(d/'scene_runtime.zip')==info['runtime_sha256'],'runtime archive')
    with zipfile.ZipFile(d/'scene_runtime.zip') as z:
        members=read(rev/'runtime_manifest.json')
        need(sorted(members)==sorted(z.namelist()),'archive membership')
        for k,h in members.items():
            with z.open(k) as f:
                need(hashlib.file_digest(f,'sha256').hexdigest()==h==sha(rev/k)==sha(rev/'migration/unpacked'/k),k)
        for k,v in read(rev/'versions.json').items():
            need(sha(rev/'source'/(k+'.py'))==sha(path/'programs'/k/('v%03d'%v)/'input/build.py'),k+' generated code')
    with zipfile.ZipFile(d/'evidence.zip') as z:need(z.testzip() is None,'evidence CRC')
    summary.update(revision=rev.name,files=len(members),usd=result['sha256'],digest=tail,delivery=str(d))
    return summary
if __name__=='__main__':
    job=Path(sys.argv[1]);job=job if job.is_absolute() else ROOT/'runs'/job
    print(json.dumps(check(job),indent=2,ensure_ascii=False))
