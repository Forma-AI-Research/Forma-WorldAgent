"""Version-pinned, noninteractive single-image reconstruction state machine."""
import os,sys,time,traceback,json,math,hashlib,platform,subprocess,shutil
from pathlib import Path
from collections import Counter
import numpy as np
from .common import Job,BASE,HERE,sha,read,dump,require,clean,encode,stamp,atomic,sha_bytes
from .brain import Brain,MODEL,credential
from .planning import ingest,analyze
from .assembly import by_id,build,summary
from .workshop import Workshop,ordinary,promote
from .contacts import inspect
from .vision import render,compare,adjust,review_rtx
from .surfaces import bake
from .remote import available
from .dynamics import protocol,test
from .publish import deliverable,release,verify_chain
from .video import movie

from .common import Hold
def gate(job,name,passed,**kw):
    job.event('gate.'+('pass' if passed else 'fail'),gate=name,**kw)
    return bool(passed)
def check_preflight(job):
    require(MODEL != 'unconfigured', 'Set FORMA_MODEL')
    credential()
    require(sys.version_info[:2]==(3,13),'Use the Python 3.13 controller environment')
    require(shutil.disk_usage(job.root).free>15*1024**3,'insufficient workspace')
    for path in ('.runtime/python','.runtime/sat.so','workers/isaac.py'):
        require((BASE/path).exists(),path+' required')
    for n in range(41):
        if available():break
        if n==40:raise Hold('No authenticated RTX verifier with matching worker digest')
        if n%8==0:job.event('verifier.wait',attempt=n)
        time.sleep(6)
    from pxr import Usd,UsdValidation
    import fcl
    fingerprint=read(job.root/'workflow.json')
    for k,h in fingerprint['files'].items():require(sha(job.root/'workflow'/k)==h,'workflow checkout mismatch')
    require(sha(BASE/'workers/isaac.py')==fingerprint['files']['workers/isaac.py'],'worker mismatch')
    require(sha(BASE/'.runtime/sat.so')==fingerprint['sat_binary'],'SAT build mismatch')
    require(sha(BASE/'.runtime/project.so')==fingerprint['projection_binary'],'projection rasterizer mismatch')
    runtime=dict(python=sys.version,host='controller',usd=Usd.GetVersion(),fcl=fcl.__version__,worker=read(BASE/'.runtime/queue/heartbeat.json'),
          model=MODEL,api_network='TLS over SSH forwarding' if os.getenv('FORMA_TLS_PORT') else 'direct HTTPS')
    dump(job.root/'environment.json',runtime)
    job.event('runtime.ready',host=runtime['host'],device=runtime['worker']['device'],model=MODEL)
def images(root):
    return [('Current reconstructed scene',root/'reference.png',1370),('Top view without architecture',root/'top.png',960)]
def usd(job,root):
    if getattr(job,'accelerated',False) and getattr(job,'rtx_meter',True):
        from .rtx_transfer import measure
        measure(job,root)
    job.process('publish_usd',[sys.executable,'-m','forma.usd',root],timeout=1200)
    job.process('audit_usd',[sys.executable,'-m','forma.audit',root],timeout=2100)
    result=read(root/'usd_check.json')
    return result
class Controller:
    def __init__(self,job,settings):
        self.job=job;self.settings=settings
        self.brain=Brain(job,settings.get('max_api_calls'))
        self.stalls=Counter();self.extra_contact={}
        self.quality=[];self.polished=False;self.visual_reworks=0;self.neutral_attempts=Counter()
        self.pilot_done=False;self.review=None;self.first_physical=None;self.at_limit=False
    def prepare(self,photo,info):
        survey,plan=analyze(self.brain,photo,info)
        plan['aspect']=info['size'][0]/info['size'][1]
        self.work=Workshop(self.brain,photo,survey,plan)
        job=self.job
        from .receipts import latest_programs
        verified=latest_programs(job,plan)
        for i,m in enumerate(plan['modules']):
            job.event('module.start',index=i+1,total=len(plan['modules']),module=m['id'])
            if verified:
                self.work.compile(m['id'],verified[m['id']],'Verified model-authored program from a sealed, incomplete run. All tests rerun from scratch.')
            else:self.work.synth(m['id'])
            if i in (0,len(plan['modules'])//2):
                root=job.root/'milestones'/('stage_%02d'%(i+1))
                sc=promote(build(plan,self.work.modules),plan)
                dump(root/'scene.json',sc)
                render(job,root,sc,'smoke')
                self.work.assembly_view=root/'reference.png'
                job.event('milestone.rendered',modules=i+1,photo=sha(root/'reference.png'))
    def rest_diagnosis(self,root,sc,issues,folder):
        from .stability import attribution,propose
        data=attribution(sc,folder/'gravity.npz',issues)
        if not data:return False
        lookup={e['id']:e for e in data}
        for issue in issues:
            if issue['kind']!='REST':continue
            row=lookup[issue['id']]
            parts=sorted(row['components'],key=lambda q:-q['along_error_mm'])
            issue['dominant_at_peak']=parts[:2]
            issue['diagnosis']='Signed contributions to the total endpoint drift, in millimeters along its displacement. Check upstream joints before changing the endpoint. Steady and peak angles are in the moving parent frame.'
        blocked={k for k,n in self.neutral_attempts.items() if n>=3}
        proposed=propose(sc,data,blocked) if len(data)==len(issues) else {}
        path=root/'stability.json'
        dump(path,dict(source=sha(folder/'gravity.npz'),measurement=data,proposed=proposed))
        self.job.event('stability.traced',revision=root.name,endpoints=len(data),source=sha(path),proposals=len(proposed))
        if not proposed:return False
        targets=self.work.plan.setdefault('spring_neutrals',{})
        targets.update(proposed)
        self.neutral_attempts.update(proposed.keys())
        self.job.event('rework.drive',revision=root.name,new_targets=proposed)
        return True
    def repair(self,root,sc,issues,reason,folder=None):
        job=self.job
        require(issues,'failed gate did not supply a diagnostic')
        sig=sorted(set((str(a['kind']),str(a.get('id',a.get('a',''))),str(a.get('b','')),str(a.get('joint',''))) for a in issues))
        h=sha_bytes(encode(sig).encode());self.stalls[h]+=1
        dump(root/'failure.json',dict(stage=reason,issues=issues,signature=h,recurrence=self.stalls[h]))
        job.event('candidate.rejected',revision=root.name,stage=reason,count=len(issues),
                  categories=dict(Counter(i['kind'] for i in issues)),recurrence=self.stalls[h])
        if reason=='physics':
            self.first_physical=None
            if folder is not None and any(e['kind']=='REST' for e in issues):
                if self.rest_diagnosis(root,sc,issues,folder):return
            # A fall may span several centimeters between steps. Expand predictive
            # contact distance on the moving pair, never the intersection tolerance.
            affected=set();b=by_id(sc)
            for x in issues:
                if x.get('trial','').startswith(('stress_','demo')):
                    for key in (x['a'],x['b']):
                        if b[key]['mass']>0:affected.add(key)
            if affected and all(self.extra_contact.get(k,0)<2 for k in affected):
                for k in affected:self.extra_contact[k]=self.extra_contact.get(k,0)+1
                job.event('rework.ccd',bodies=sorted(affected),profile=self.extra_contact)
                if getattr(self.work,'router',None):job.event('repair.applied',level=1,kind='predictive contact',bodies=sorted(affected))
                return
        if self.stalls[h]>=3:
            for i in issues:i['recurrence']='Same issue persisted at least three revisions. Re-examine local/world transforms, support chains and pivots, redesign involved construction while preserving function.'
        self.work.address(sc,issues,images(root) if (root/'reference.png').is_file() else ())
    def scene(self,root):
        sc=self.work.scene(root)
        for b in sc['bodies']:
            if self.extra_contact.get(b['id']):b['contact_profile']=self.extra_contact[b['id']]
        dump(root/'scene.json',sc);dump(root/'protocol.json',protocol(sc))
        return sc
    def correct_rtx(self,root,sc,full,q):
        metrics=read(full/'rtx.json')
        defects=[f for f in q['structural_failures'] if f['module'] in self.work.modules]
        plan=self.work.plan
        if defects:
            for f in defects[:3]:
                self.work.patch(f['module'],encode(f),[('RTX render',full/'rtx_Reference.png',1344),*images(root)])
        else:
            level=metrics[0]['mean'];mult=np.clip(q['intensity_ratio'],.28,3.6)
            if .95<mult<1.05:mult=float(np.clip((128/max(4,level))**1.65,.4,2.6))
            plan['rtx_factor']=float(np.clip(sc['rtx_factor']*mult,12,780))
            for i,v in enumerate(metrics[1:]):
                if not v['passed']:
                    old=plan['views'][i];c=plan['camera']
                    plan['views'][i]={**c,'hfov':max(39,c['hfov']*.78),'yaw_deg':c['yaw_deg']+(i-1)*8}
            if plan.get('method')=='object_programs_v1':plan['review_views']=list(plan['views'])
            self.job.event('rework.rtx',factor=plan['rtx_factor'])

    def operate(self,image):
        job=self.job
        check_preflight(job)
        photo,info=ingest(job,image)
        self.prepare(photo,info)
        from .adaptive import run_stages
        return run_stages(self)
def run(path,image):
    job=Job(path);start=time.time()
    settings=read(job.root/'workflow.json')['policy']
    job.event('job.start',id=job.root.name,workflow=sha(job.root/'workflow.json'),settings=settings)
    job.limits=settings['review_limits']
    if settings.get('compact'):
        job.accelerated=True
        from .express import Express
        ctl=Express(job,settings)
    else:
        ctl=Controller(job,settings)
    try:
        info=ctl.operate(image)
        row=dict(status=info['status'],revision=info['revision'],sha256=info['usd']['usd_sha256'],api=info['api'],
                 delivery=str(job.root/'delivery'),seconds=round(time.time()-start,3))
    except Exception as ex:
        row=dict(status='HOLD' if isinstance(ex,Hold) else 'FAILED',type=type(ex).__name__,error=clean(ex)[:1600],
                 seconds=round(time.time()-start,3),api=ctl.brain.stats())
        atomic(job.root/'traceback.txt',clean(traceback.format_exc()))
    job.event('job.end',**row)
    row['events']=verify_chain(job.log)
    dump(job.root/'result.json',row)
    print(encode(row),flush=True)
    return 0 if row['status'] in ('PASS','REVIEW') else 2
if __name__=='__main__':sys.exit(run(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve()))
