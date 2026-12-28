"""Coordinate planning, object modeling, assembly and review with a shared action inventory."""
from .common import dump,sha,encode
from . import dependency_graph as graph
from .director import plan_scene
from .drafting import Studio
from .constraints import catalog
from .repair_router import RepairRouter
from copy import deepcopy
import numpy as np

class Planner:
    def run(self,ctl,photo,info):
        survey,plan=plan_scene(ctl.brain,photo,info)
        plan['v08']=True
        g=graph.planned(plan)
        dst=ctl.job.root/'analysis/dependency_graph.json'
        dump(dst,g)
        dump(dst.parent/'constraints.json',catalog(plan,g))
        ctl.job.event('agent.planned',edges=len(g['edges']),sha256=sha(dst))
        return survey,plan,g

class Modeler(Studio):
    def author_all(self):
        super().author_all()
        self.job.event('agent.modeled',modules=len(self.modules))
    def patch(self,k,request,*args,**kw):
        # Tell the model which neighboring interfaces a local edit must preserve.
        schedule=getattr(self,'schedule',None)
        if schedule:
            impact=graph.impact(schedule.graph,{k:3})
            direct=[n for n,action in impact.items() if action!='REUSE' and n!=k]
            if direct:
                request+='\nPreserve interfaces to dependent assemblies. Check contact, attachment and full travel against '+encode(direct[:12])
        return super().patch(k,request,*args,**kw)

class Assembler:
    def __init__(self):
        self.entries={}
    def run(self,ctl,root,scope):
        w=ctl.work
        self.scope=scope
        self.cache_hits=[];self.misses=[];self.sweeps={}
        self.pack_log=[];self.registration={}
        w.assembler=self
        scene=ctl.scene(root)
        # Use the assembled poses and joint sweeps to refine the planned graph.
        measured=graph.actual(w.plan,scene,self.sweeps)
        dump(root/'dependency_graph.json',measured)
        return scene,measured
    def envelopes(self,sc,plan,calculate):
        # A pose trajectory is local to a closed joint tree. Never split one.
        owners={b['id']:b['module'] for b in sc['bodies']}
        if any(b['joint'] and owners.get(b['joint']['parent'])!=b['module'] for b in sc['bodies']):
            self.sweeps=calculate(sc,plan)
            self.misses.extend(self.sweeps)
            return self.sweeps
        out={}
        for m in plan['modules'][1:]:
            k=m['id']
            group=[b for b in sc['bodies'] if b['module']==k]
            sig=graph.digest([plan.get('actions_frozen'),m['yaw_deg'],m['origin'],group])
            cached=self.entries.get(k)
            if cached and cached[0]==sig:
                out[k]=cached[1]
                self.cache_hits.append(k)
            else:
                out[k]=calculate(dict(sc,bodies=group),dict(plan,modules=[plan['modules'][0],m]))[k]
                self.entries[k]=(sig,out[k])
                self.misses.append(k)
        self.sweeps=out
        return out
    def pins(self,plan):
        # Constrain untouched placements first; if impossible solve with every original constraint.
        offsets=plan.get('placement_fit',{}).get('offsets',{})
        return {k:v for k,v in offsets.items() if self.scope.get(k)=='REUSE'}

class Reviewer:
    def run(self,pipeline,c,stage,check):
        if stage in c.reports:return
        check(c,stage)
        pipeline.job.event('agent.reviewed',stage=stage,revision=c.root.name,
                           passed=bool(c.reports[stage]['passed']))
    def route(self,report,stage,work):
        from .dependency_graph import impact
        owner=work.schedule.graph.get('owners',{})
        seeds={}
        def add(key,level):
            k=owner.get(key,key)
            if k in work.modules:seeds[k]=max(seeds.get(k,0),level)
        for f in report.get('findings',[])+report.get('structural_failures',[]):
            add(f.get('module'),3)
        for row in report.get('moves',[]):add(row['id'],2)
        for row in report.get('replans',[]):add(row['module'],3)
        for row in report.get('issues',[]):
            if isinstance(row,dict):
                for k in ('a','b','body','joint'):
                    if isinstance(row.get(k),str):add(row[k],2)
        for k in report.get('inventory',{}):add(k,3)
        for row in report.get('palette_edits',[]):seeds['material:'+row['material']]=2
        if report.get('change_camera'):seeds['camera']=2
        if report.get('change_exposure'):seeds['environment']=2
        return dict(stage=stage,seeds=seeds,impact=impact(work.schedule.graph,seeds))

class Scheduler:
    def __init__(self,ctl,photo,info):
        self.ctl=ctl
        ctl.job.v08=True
        self.planner=Planner()
        survey,plan,self.graph=self.planner.run(ctl,photo,info)
        self.modeler=ctl.work=Modeler(ctl.brain,photo,survey,plan)
        self.modeler.schedule=self
        self.modeler.router=RepairRouter(self.modeler)
        self.assembler=Assembler()
        self.reviewer=Reviewer()
        self.base={};self.parent=None;self.pending=None
        self.modeler.author_all()
    def restore(self,c):
        self.graph=c.v08_graph;self.base=c.v08_snapshot;self.parent=c.root.name
        self.pending=None
    def dispatch(self,c,stage):
        self.pending=self.reviewer.route(c.reports[stage],stage,self.modeler)
        self.ctl.job.event('agent.dispatch',parent=c.root.name,**self.pending)
    def run(self,root):
        router=getattr(self.modeler,'router',None)
        if router and self.pending and router.parent:
            self.pending['repair_levels']={k:r['level'] for k,r in router.routes.items()}
            router.submitted()
        now=graph.snapshot(self.modeler)
        seeds=graph.changes(self.base,now)
        scope=graph.impact(self.graph,seeds)
        # Changed inputs decide rebuilds. Keep requested neighbours in the local solve.
        if self.pending:
            for k,v in self.pending['impact'].items():
                if v!='REUSE' and scope[k]=='REUSE':scope[k]='RECHECK'
        a=self.assembler
        sc,g=a.run(self.ctl,root,scope)
        after=graph.snapshot(self.modeler)
        seeds.update(graph.changes(now,after))
        positions=self.modeler.plan['placement_fit']['offsets']
        for k,row in positions.items():
            if self.base and self.base.get('offsets',{}).get(k)!=row:seeds.setdefault(k,2)
        after['offsets']=deepcopy(positions)
        final=graph.impact(g,seeds)
        for k,v in scope.items():
            if graph.LEVEL.index(v)>graph.LEVEL.index(final[k]):final[k]=v
        details=dict(parent=self.parent,route=self.pending,changed=seeds,scope=final,
                     envelope_hits=sorted(set(a.cache_hits)),computed=sorted(set(a.misses)),
                     packing=a.pack_log,registration=a.registration,
                     graph=sha(root/'dependency_graph.json'),full_evidence_required=True)
        dump(root/'incremental.json',details)
        self.ctl.job.event('agent.assembled',revision=root.name,sha256=sha(root/'incremental.json'),
                           reused=len(details['envelope_hits']),computed=len(details['computed']))
        self.graph=g
        self.next_state=(g,after)
        return sc
