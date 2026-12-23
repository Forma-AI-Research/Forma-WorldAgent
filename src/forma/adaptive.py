"""Stage-local searches. A selected revision owns its evidence and all its assets."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass,field
from .common import Hold,clean,read,dump,sha,require
from .controller import usd,gate
from .contacts import inspect
from .vision import render,compare,review_rtx,adjust
from .workshop import ordinary
from .dynamics import test
from .publish import deliverable,release,review_delivery,seal
from . import incremental_review as ir
from .brain import RemoteError
from http.client import HTTPException

STAGES=('geometry','draft','final','usd','pilot','full','rtx','migration')
CHECKS=('geometry','final','usd','pilot','full','rtx','migration')
# Immutable version counters, API history and diagnostic history are never rolled back.
STATE=('plan','codes','modules','versions','encoded','contract_issues','deferred')

def rank_visual(v):
    severe=[e for e in v.get('findings',[]) if e['severity']!='minor']
    # Keep explicit omissions first, without also counting the same report
    # under "critical" and as a failed field. Use continuous quality for
    # broad fields: passing by a point must not hide a collapse elsewhere.
    critical={e.get('module') for e in severe if e['severity']=='critical'}
    owners={e.get('module') for e in severe if e.get('module')!='shell'}
    mean=float(v.get('mean',0));wide=float(v.get('field_mean',mean))
    worst=min([r['score'] for r in v.get('fields',{}).values() if r['visible']] or [wide])
    score=.57*mean+.33*wide+.10*worst-1.05*len(owners)
    return (int(v.get('pixels_ok',True)),int(v.get('complete',True)),
            -len(v.get('missing',[])),-len(critical),round(score,3),
            -len(v.get('below_target',[])),-len(severe))

def merit(reports,stage):
    """Prioritize a complete scene. Preserve earlier working tests when editing later."""
    r=reports[stage]
    visual=reports.get('final',reports.get('draft',{}))
    geo=reports['geometry']
    prefix=(int(geo.get('complete',True)),int(geo['passed']),-len(geo.get('issues',[])))
    if stage in ('draft','final'):
        return (*prefix,int(r['passed']),*rank_visual(r))
    if stage=='geometry':
        return (*prefix,-sum(float(x.get('depth_m',0)) for x in r['issues']))
    prior=CHECKS[2:CHECKS.index(stage)]
    passed=tuple(int(reports[k]['passed']) for k in prior)
    detail=r.get('checks',{})
    return (*prefix,int(visual.get('complete',True)),int(visual.get('passed',False)),*passed,
            int(r['passed']),int(not r.get('unavailable')),int('native' in detail),
            -len(r.get('issues',[]))-len(r.get('structural_failures',[])),
            *rank_visual(visual),-float(detail.get('gravity',{}).get('peak_mm',0)))

@dataclass
class Candidate:
    root:object
    scene:dict
    state:dict
    contacts:dict
    reports:dict=field(default_factory=dict)
    folders:dict=field(default_factory=dict)

def unavailable(reason):
    return dict(passed=False,unavailable=True,summary=clean(str(reason))[:380],issues=[])

def review_inputs(work,root,scene,prior,defer=False):
    """Overlap independent local detail views with mesh and joint checks.

    The final meshes are already sealed by Blender here. Both tasks read the
    same version. Only an actual review may request an inference or score it.
    """
    actions_frozen=work.plan.get('actions_frozen',False)
    if not actions_frozen:return inspect(scene,root,181),None
    from .structure import inspect as inspect_structure
    from .alignment import select_views
    from .focus import zooms
    keys=[] if defer else select_views(work.plan,prior)
    with ThreadPoolExecutor(max_workers=1) as pool:
        focus=pool.submit(zooms,work,root,scene,keys) if keys else None
        mesh=inspect(scene,root,181)
        check=inspect_structure(scene,root,work.plan['modules'],illustrate=True)
        if focus is not None:
            try:focus.result()
            except (ValueError,KeyError,OSError,RuntimeError,IndexError) as error:
                # Let the original reviewer regenerate a missing crop on demand.
                work.job.event('detail.retry_pending',revision=root.name,reason=clean(str(error))[:240])
    return mesh,check

class Pipeline:
    def __init__(self,ctl):
        self.ctl=ctl
        self.job=ctl.job
        self.work=ctl.work
        self.limits=self.job.limits
        require(all(type(self.limits[k]) is int and self.limits[k]>=1 for k in STAGES),'invalid stage round limit')
        self.serial=0
        self.journal=[]
        self.schedule=getattr(ctl,'schedule',None)
        self.router=getattr(self.work,'router',None)
        self.repairs=ir.Repairs(self.job)
        self.parent=None

    def restore(self,c):
        self.parent=c
        if getattr(self,'schedule',None):self.schedule.restore(c)
        for k,v in c.state.items():setattr(self.work,k,deepcopy(v))
        self.ctl.extra_contact=deepcopy(c.contacts)
        self.ctl.review=c.reports.get('final',c.reports.get('draft'))

    def build(self,final,stage):
        self.serial+=1
        root=self.job.root/'revisions'/('r%03d'%self.serial)
        self.job.event('candidate.start',revision=root.name,production=final,stage=stage)
        sc=self.schedule.run(root) if self.schedule else self.ctl.scene(root)
        state={k:deepcopy(getattr(self.work,k)) for k in STATE if hasattr(self.work,k)}
        c=Candidate(root,sc,state,deepcopy(self.ctl.extra_contact))
        if self.schedule:c.v08_graph,c.v08_snapshot=self.schedule.next_state
        proxy=inspect(sc,None,51)
        dump(root/'solids.json',proxy)
        self.repairs.check(self.parent,c,stage,proxy)
        c.appearance_source=ir.reuse(self.work,self.parent,c,stage)
        if not c.appearance_source:
            render(self.job,root,sc,'final' if final else 'draft')
        defer=stage=='geometry' or bool(c.appearance_source)
        mesh,check=review_inputs(self.work,root,sc,self.ctl.review,defer=defer)
        if defer and stage=='geometry':
            self.job.event('detail.deferred',revision=root.name)
        dump(root/'geometry.json',mesh)
        scans=[proxy,mesh]
        if (root/'forecast.json').exists():scans.append(read(root/'forecast.json'))
        issues=[]
        seen=set()
        for scan in scans:
            for x in ordinary(sc,scan):
                sig=tuple(x.get(k) for k in ('kind','a','b','joint'))
                if sig not in seen:issues.append(x);seen.add(sig)
        coverage=read(root/'coverage.json') if (root/'coverage.json').exists() else {'passed':True}
        if check is not None:
            self.job.event('structure.measured',revision=root.name,branches=len(check['structures']),
                           openings=len(check['openings']),sha256=sha(root/'structure.json'))
            if not check['passed']:
                coverage['passed']=False
                for k,rows in check['errors'].items():coverage.setdefault('issues',{})[k]=' '.join(rows)
        c.reports['geometry']=dict(passed=coverage['passed'] and all(x['passed'] for x in scans),
                                   complete=coverage['passed'],issues=issues,inventory=coverage.get('issues',{}))
        gate(self.job,'geometry',c.reports['geometry']['passed'],revision=root.name,conflicts=len(issues))
        return c

    def visual(self,c,final):
        root=c.root
        try:
            if final and getattr(c,'appearance_source',None):
                rev=read(root/'visual.json')
                self.job.event('vision.reused',revision=root.name,source=c.appearance_source,
                               sha256=sha(root/'visual.json'),passed=rev['passed'],mean=rev['mean'])
            else:rev=compare(self.work,root,c.scene,final,self.ctl.review)
        except (ValueError,Hold,RemoteError,OSError,HTTPException) as error:
            rev=dict(unavailable(error),mean=0,scores={},pixels_ok=False,complete=False,findings=[],
                     candidate_sha256=sha(root/'reference.png'))
            dump(root/'visual.json',rev)
            self.job.event('stage.unavailable',revision=root.name,stage='final' if final else 'draft',reason=rev['summary'])
        if self.work.plan.get('actions_frozen',False) and hasattr(self.work,'feedback'):
            if final and getattr(c,'appearance_source',None):
                # A copied observation must not inflate recurrence in the feedback ledger.
                prior=root.parent/c.appearance_source/'feedback.json'
                if prior.exists():
                    data=read(prior)
                    dump(root/'feedback.json',dict(data,revision=root.name,parent=c.appearance_source,effects={}))
            else:self.work.feedback.observe(root,c.scene,self.work.plan,rev)
        self.ctl.quality.append(dict(revision=root.name,final=final,passed=rev['passed'],mean=rev['mean'],scores=rev['scores']))
        dump(self.job.root/'quality.json',self.ctl.quality)
        if final:
            doc={p:sha(root/p) for p in ('scene.json','plan.json','reference.png','visual.json')}
            if (root/'coverage.json').is_file():doc['coverage.json']=sha(root/'coverage.json')
            for name in ('enclosure.json','structure.json','inspection.png','surface_check.json','surface_pairs.png','visibility.json','detail_pairs.png','detail_pairs.json'):
                if (root/name).exists():doc[name]=sha(root/name)
            if self.work.plan.get('actions_frozen',False):
                doc['contract']=sha(self.job.root/'analysis/interaction_contract.json')
                for name in ('blocked.json','feedback.json','appearance_reuse.json','dependency_graph.json','incremental.json','relation_review.json'):
                    if (root/name).is_file():doc[name]=sha(root/name)
            dump(root/'appearance_lock.json',doc)
            self.job.event('appearance.locked',revision=root.name,final=True,passed=rev['passed'],sha256=sha(root/'appearance_lock.json'))
        return rev

    def evaluate(self,c,stage):
        if getattr(self,'schedule',None):
            return self.schedule.reviewer.run(self,c,stage,self._evaluate)
        return self._evaluate(c,stage)

    def _evaluate(self,c,stage):
        if stage in c.reports:return
        root,sc=c.root,c.scene
        if stage in ('draft','final'):
            report=self.visual(c,stage=='final')
        elif stage=='usd':
            report=usd(self.job,root)
            if not report['passed']:
                report=dict(report,issues=ordinary(sc,read(root/'usd_contacts.json')))
        else:
            try:
                if stage in ('pilot','full'):
                    # One simulation owns both verdicts. Publish full only at the full gate.
                    if not hasattr(c,'paired'):
                        c.paired={}
                        folder,both=test(self.job,root,sc,'full')
                        base=read(folder/'pilot_verified.json')
                        require(base['version']==both['version']==sha(root/'scene.usd'),'stale simulation evidence')
                        if both['passed']:
                            require(base['passed'] and both['checks']['demo']['passed'] and
                                    both['checks']['demo']['trace_sha256']==sha(folder/'demo.npz'),
                                    'unbound full trace')
                        c.paired={'pilot':base,'full':both}
                        c.folders.update(pilot=folder,full=folder)
                        self.job.event('simulation.shared',revision=root.name,version=both['version'],
                                       pilot=base['passed'],full=both['passed'],proof=sha(folder/'pilot_verified.json'))
                    report=c.paired.get(stage) or unavailable('shared simulation unavailable')
                elif stage=='rtx':
                    full=c.folders.get('full')
                    if full is None or not (full/'rtx.json').is_file():
                        report=unavailable('no RTX frames in full simulation')
                    else:report=review_rtx(self.work,root,sc,full)
                elif stage=='migration':
                    folder,report=deliverable(self.job,root,sc)
                    c.folders[stage]=folder
                else:raise ValueError('unknown stage '+stage)
            except (RuntimeError,ValueError,OSError,KeyError,IndexError,RemoteError,HTTPException) as ex:
                # Independent checks still run. Missing evidence can never qualify.
                report=unavailable(ex)
                self.job.event('stage.unavailable',revision=root.name,stage=stage,reason=report['summary'])
        c.reports[stage]=report
        gate(self.job,stage,report['passed'],revision=root.name,unavailable=report.get('unavailable',False))

    def correct(self,c,stage,attempt):
        r=c.reports[stage]
        if r.get('unavailable'):return False
        if getattr(self,'schedule',None):self.schedule.dispatch(c,stage)
        if getattr(self,'router',None):self.router.open(c,stage,attempt)
        if stage in ('draft','final'):
            self.job.event('vision.correction',revision=c.root.name,stage=stage,index=attempt)
            if hasattr(self.work,'tune'):
                self.work.tune(dict(r,registration_retry=attempt>1),c.root,c.scene,stage=='final')
            else:adjust(self.work,c.root,c.scene,r)
        elif stage=='rtx':
            self.ctl.correct_rtx(c.root,c.scene,c.folders['full'],r)
        elif r.get('issues'):
            kind={'geometry':'geometry','usd':'usd_geometry','migration':'migration'}.get(stage,'physics')
            issues=deepcopy(r['issues'])
            self.repairs.observe(c,stage,issues)
            self.ctl.repair(c.root,c.scene,issues,kind,c.folders.get(stage))
        elif stage=='geometry' and r.get('inventory'):
            tasks=[(k,v) for k,v in r['inventory'].items() if k in self.work.modules]
            if not tasks:return False
            for k,issue in tasks:self.work.patch(k,'Restore the assigned objects and actions. '+issue)
        else:return False
        return True

    def rebuild(self,stage):
        # A changed scene is a new immutable version. Recertify earlier checks
        # without reopening their edit loops. Only identical appearance may be reused.
        final=stage not in ('geometry','draft')
        c=self.build(final,stage)
        if stage=='draft':self.evaluate(c,'draft')
        if final:
            for step in CHECKS[1:CHECKS.index(stage)+1]:
                self.evaluate(c,step)
        return c

    def select(self,stage,current):
        attempts=[]
        if stage in ('geometry','final'):
            current=self.rebuild(stage)
        else:self.evaluate(current,stage)
        best=current;eligible=True
        for i in range(1,self.limits[stage]+1):
            score=merit(current.reports,stage)
            recorded=[int(eligible),*score] if getattr(self,'router',None) else list(score)
            attempts.append(dict(revision=current.root.name,score=recorded,passed=current.reports[stage]['passed']))
            self.job.event('review.scored',stage=stage,attempt=i,**attempts[-1])
            if eligible and score>merit(best.reports,stage):best=current
            # Start the next repair from the best eligible scene, even after a rollback.
            self.restore(best)
            if best.reports[stage]['passed'] or i>=self.limits[stage]:break
            try:
                if not self.correct(best,stage,i):break
                current=self.rebuild(stage)
                if getattr(self,'router',None):
                    eligible=self.router.close(current,merit(current.reports,stage)>merit(best.reports,stage))
                    if not eligible:self.job.event('repair.rollback',revision=current.root.name,restored=best.root.name)
            except (ValueError,RuntimeError,KeyError,IndexError,ArithmeticError,RemoteError,OSError,HTTPException) as ex:
                # A failed correction cannot destroy the last executable revision.
                self.restore(best)
                if hasattr(self.work,'feedback'):self.work.feedback.pending=None
                reason=clean(str(ex))[:360]
                if getattr(self,'router',None):self.router.discarded(reason)
                self.job.event('correction.discarded',stage=stage,reason=reason,base=best.root.name)
                attempts.append(dict(revision=None,error=reason))
                break
        self.restore(best)
        entry=dict(stage=stage,limit=self.limits[stage],attempts=attempts,selected=best.root.name,passed=best.reports[stage]['passed'])
        self.journal.append(entry)
        dump(self.job.root/'review_rounds.json',self.journal)
        self.job.event('review.selected',stage=stage,selected=best.root.name,attempts=len(attempts),passed=entry['passed'])
        return best

    def run(self):
        c=None
        for stage in STAGES:
            c=self.select(stage,c)
            if stage in ('draft','final'):
                dump(self.job.root/('best_'+stage+'.json'),dict(revision=c.root.name,view=sha(c.root/'reference.png'),
                     visual=sha(c.root/'visual.json'),passed=c.reports[stage]['passed']))
        require(read(c.root/'appearance_lock.json')['scene.json']==sha(c.root/'scene.json'),'candidate changed after review')
        dump(c.root/'qualification.json',c.reports)
        if all(c.reports[k]['passed'] for k in CHECKS):
            return release(self.work,c.root,c.folders['full'],c.folders['migration'])
        if not (c.root/'runtime_manifest.json').exists():seal(self.job,c.root)
        return review_delivery(self.work,c.root,c.reports,c.folders,self.journal)

def run_stages(ctl):
    return Pipeline(ctl).run()
