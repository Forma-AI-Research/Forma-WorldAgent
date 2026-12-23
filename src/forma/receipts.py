"""Exact-request recovery after a terminal technical failure.

No previous asset is loaded. A matching Responses API receipt may be reused
only for generation, never for final acceptance or a measurement.
"""
from pathlib import Path
import json,sys,os
from .common import BASE,sha,sha_bytes,read,encode,require
def eligible(label):
    return label in ('survey','layout','projection_review') or label.startswith(('author_','rewrite_','edit_'))
def recovery(job,model):
    if not (job.root/'workflow.json').exists():return {}
    current=read(job.root/'workflow.json')
    if not current['policy'].get('recover_exact_generation',False):return {}
    store={}
    pinned=current.get('exact_parent') if current.get('mode')=='resume_exact' else None
    if current.get('mode')=='resume_exact':
        require(pinned and Path(pinned).name==pinned and pinned not in ('.','..'),'bad source')
    sources=current.get('exact_sources') or ({pinned:current['parent_digest']} if pinned else {})
    if pinned:
        require(all(Path(k).name==k and k not in ('.','..') for k in sources),'invalid source list')
        require(sources.get(pinned)==current['parent_digest'],'invalid head')
    markers=[BASE/'runs'/key/'result.json' for key in reversed(sources)] if pinned else sorted((BASE/'runs').glob('*/result.json'))
    valid_sources=set()
    for marker in markers:
        root=marker.parent
        if root==job.root or root.is_symlink():continue
        try:
            result=read(marker)
            if result.get('status') not in ('FAILED','HOLD'):continue
            earlier=read(root/'workflow.json')
            if current['input_sha256']!=earlier['input_sha256'] or earlier['job']!=root.name:continue
            evidence=[json.loads(s) for s in (root/'events.jsonl').read_text().splitlines() if s]
            if pinned:
                require(result['status']=='FAILED' and result['events']['digest']==sources[root.name],'outage identity')
                require(earlier['mode']in ('fresh','resume_exact') and evidence[0]['workflow']==sha(root/'workflow.json'),'origin code identity')
                if earlier['mode']=='resume_exact':
                    require(sources.get(earlier['exact_parent'])==earlier['parent_digest'],'incomplete parent chain')
                require(earlier['policy']==dict(current['policy'],recover_exact_generation=earlier['mode']=='resume_exact'),'origin policy')
            prev='';begun={};valid={}
            for i,row in enumerate(evidence):
                h=row.pop('event_hash')
                require(row['parent_hash']==prev and h==sha_bytes(encode(row).encode()) and row['seq']==i+1,'chain')
                prev=h
                if row['event']=='api.start':
                    begun[row['id']]=row
                if row['event']!='api.end' or row['status']!='completed' or row.get('recovered_from'):continue
                req=begun[row['id']];label=req['stage']
                safe=eligible(label) or (pinned and label in ('inventory_detail','independent_details','place_missing','visual_critique'))
                if not safe or req['model']!=model or not row['model'].startswith(model):continue
                folder=root/'api'/('%04d_%s'%(req['id'],label))
                receipt=read(folder/'usage.json')
                require(receipt.get('response_id') and all(row[k]==v for k,v in receipt.items()),'usage')
                require(sha(folder/'result.txt')==row['result_sha256'],'result')
                require(read(folder/'request.json')['request_sha256']==req['request_sha256'],'request')
                if pinned:
                    require(sha(folder/'meter.json')==row['meter_sha256'],'original meter')
                    require(row['label']==label and receipt['model']==model,'response label or model')
                valid[req['request_sha256']]=(folder,row['result_sha256'],receipt)
            require(len(evidence)==result['events']['length'] and result['events']['digest']==prev and
                evidence[-1]['event']=='job.end' and evidence[-1]['status']==result['status'],'terminal marker')
            store.update(valid)
            valid_sources.add(root.name)
        except Exception:continue
    if pinned and valid_sources!=set(sources):return {}
    return store
def lookup(record,label,num,model):
    file,h,receipt=record
    require(label==receipt['label'] and receipt['model'].startswith(model),'generation mismatch')
    text=(file/'result.txt').read_text(encoding='utf-8')
    require(sha_bytes(text.encode('utf8'))==h,'generation source changed')
    row=dict(id=num,label=label,model=receipt['model'],status='completed',response_id=receipt['response_id'],
             input_tokens=0,cached_tokens=0,output_tokens=0,reasoning_tokens=0,recovered_from=str(file.relative_to(BASE/'runs')),
             original_counts={k:receipt[k] for k in ('input_tokens','output_tokens','cached_tokens','reasoning_tokens')})
    return text,row

def author_edits(folder,events,plan):
    """Replay only authenticated material, camera and exposure edits.
    Never read a prior scene, acceptance score, image or physical result as input.
    """
    import copy,re
    from .planning import check_camera
    from .surfaces import check_mat
    updates={};evidence=[];last=None
    palette=copy.deepcopy(plan.get('palette',[]))
    for e in events:
        kind=e['event']
        if kind=='programs.recovered':
            p=folder/'program_recovery.json'
            require(sha(p)==e['provenance'],'parent provenance')
            edits=read(p).get('appearance',{})
            if edits:
                updates={k:v for k,v in edits.items() if k in ('palette','camera','exposure')}
                palette=updates.get('palette',palette)
                evidence.append(dict(source='previous',sha256=e['provenance']))
        elif kind=='api.end' and e['label'] in ('visual_critique','visual_final') and e['status']=='completed':
            last=e
        elif kind=='vision.rework':
            require(last and last['model']==read(folder/'workflow.json')['model'] and last.get('response_id'),'missing edit request')
            p=folder/'api'/('%04d_%s'%(last['id'],last['label']))/'result.txt'
            require(sha(p)==last['result_sha256'],'changed adjustment')
            response=read(p)
            if response['change_camera']:updates['camera']=response['camera']
            updates['exposure']=float(e['exposure'])
            for patch in response['palette_edits']:
                for m in palette:
                    if m['name']==patch['material'] and re.fullmatch('#[0-9a-fA-F]{6}',patch['color']) and 0<=patch['roughness']<=1 and 0<=patch['metallic']<=1:
                        m.update({k:patch[k] for k in ('color','roughness','metallic')})
                        updates['palette']=palette
            evidence.append(dict(source=str(p.relative_to(folder)),sha256=last['result_sha256'],event=e['seq']))
            last=None
    if 'camera' in updates:check_camera(updates['camera'],plan['room'])
    if 'exposure' in updates:require(-5<=updates['exposure']<=5,'exposure range')
    if 'palette' in updates:
        require(len(palette)==len(plan['palette']),'material count')
        for a,b in zip(plan['palette'],palette):
            require(a.keys()==b.keys() and all(a[k]==b[k] for k in a if k not in ('color','roughness','metallic')),'material identity')
            check_mat(b)
    return updates,evidence

def checkpoint(events):
    """Prefer a complete source tree exercised furthest downstream.
    Only an index of program receipts is returned, not an asset or a verdict.
    A later edit can regress the assembly. Use recency to break equal coverage.
    """
    tested={};tag=None
    order={'mesh':0,'pilot':1,'visual':2,'production':3,'full':4,'stress':5,'rtx':6,'migration':7}
    for i,e in enumerate(events):
        label=e['event']
        if label=='assembly.built':tag=e['revision']
        if not tag:continue
        if label=='gate.pass' and e.get('gate')=='mesh_and_sweep' and e['revision']==tag:
            tested[tag]={'revision':tag,'stage':'mesh','seq':e['seq']}
        if tag not in tested:continue
        stage=None
        if label=='isaac.verified':
            stage={'pilot':'pilot','full':'full','portable':'migration'}.get(e['mode'])
        elif label=='vision.review':stage='production' if e.get('final') else 'visual'
        elif label in ('rework.ccd','stress.verified'):stage='stress'
        elif label=='isaac.visual':stage='rtx'
        elif label=='migration.verified':stage='migration'
        if stage and order[stage]>order[tested[tag]['stage']]:
            tested[tag].update(stage=stage,seq=e['seq'])
    if not tested:return None
    return max(tested.values(),key=lambda row:(order[row['stage']],row['seq']))

def latest_programs(job,plan):
    """Recover only automatically owned code after a sealed, incomplete run.

    The previous scene and any prior verdicts are never inputs. Use the most
    recent interrupted job and its most thoroughly exercised complete source set. A failed hash check falls back to authoring.
    """
    current=read(job.root/'workflow.json')
    outage=current['policy'].get('recover_programs_after_outage',False)
    resume=current['policy'].get('recover_source_after_budget',False)
    if not (outage or resume):return None
    label_digest=sha(job.root/'analysis/contract.json')
    modules={m['id'] for m in plan['modules']}
    from .common import dump,stem
    from .publish import verify_chain
    source_roots=sorted((BASE/'runs').glob('*/result.json'),key=lambda p:p.stat().st_mtime_ns,reverse=True)
    for marker in source_roots:
        folder=marker.parent
        if folder==job.root or folder.is_symlink():continue
        try:
            summary=read(marker)
            interrupted=outage and summary['status']=='FAILED' and summary['type'] in ('RemoteError','OSError','SSLError','TimeoutError',
                'ConnectionResetError','RemoteDisconnected','BadStatusLine','IncompleteRead','SSLEOFError','ConnectionError')
            exhausted=resume and summary['status']=='HOLD' and summary['type']=='Hold' and (
                summary.get('error','').startswith(('visual acceptance not reached','exhausted candidate budget','repeated unsolved')))
            if not (interrupted or exhausted):continue
            frozen=read(folder/'workflow.json')
            if frozen['input_sha256']!=current['input_sha256'] or frozen['files']['src/forma/kit.py']!=current['files']['src/forma/kit.py']:continue
            require(frozen['job']==folder.name and sha(folder/'analysis/contract.json')==label_digest,'contract changed')
            log=folder/'events.jsonl'
            require(verify_chain(log)==summary['events'],'incomplete event history')
            events=[json.loads(t) for t in log.read_text().splitlines()]
            require(events[-1]['event']=='job.end' and events[-1]['status']==summary['status'] and events[-1]['type']==summary['type'],'not terminal')
            require(events[0]['workflow']==sha(folder/'workflow.json'),'workflow digest')
            require(any(e['event']=='contract.frozen' and e['sha256']==label_digest for e in events),'contract provenance')
            require(any(e['event']=='input.ingested' and e['sha256']==current['input_sha256'] for e in events),'image provenance')
            selected=checkpoint(events)
            if not selected:continue
            tag=stem(selected['revision'])
            build=next(e for e in events if e['event']=='assembly.built' and e['revision']==tag)
            accepted={e['module']:e for e in events if e['event']=='module.accepted' and e['seq']<build['seq']}
            require(set(accepted)==modules,'no complete module set')
            verified={};programs={}
            for k,e in accepted.items():
                p=folder/'programs'/stem(k)/('v%03d'%e['version'])/'input'/'build.py'
                require(p.resolve().is_relative_to(folder) and sha(p)==e['sha256'],'modified program')
                require(sha(folder/'revisions'/tag/'source'/(k+'.py'))==e['sha256'],'unmatched published source')
                verified[k]=dict(origin=str(p.relative_to(BASE/'runs')),sha256=e['sha256'],accepted_at=e['seq'])
                programs[k]=p.read_text(encoding='utf8')
            edits,history=author_edits(folder,events[:build['seq']-1],plan)
            proof=dict(parent=folder.name,events=summary['events'],revision=tag,checkpoint=selected,programs=verified,photo=current['input_sha256'],
                       contract=label_digest,reason=summary['type'],outcome=summary['status'],appearance=edits,edit_evidence=history)
            dump(job.root/'program_recovery.json',proof)
            job.event('programs.recovered',origin=folder.name,revision=tag,count=len(programs),
                      provenance=sha(job.root/'program_recovery.json'))
            plan.update(edits)
            return programs
        except (ValueError,KeyError,TypeError,StopIteration,OSError,json.JSONDecodeError):continue
    return None
