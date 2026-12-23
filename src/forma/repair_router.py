"""Choose the repair scope for each failing constraint."""
from collections import Counter
from copy import deepcopy
from .common import clean,dump,Hold
from .brain import RemoteError
from .dependency_graph import digest
from . import constraints, constraint_solver, parameter_repair, repair_evaluator
from http.client import HTTPException

class RepairRouter:
    def __init__(self,studio):
        self.work=studio;self.job=studio.job
        self.failed=Counter();self.routes={};self.stages=[];self.proposed=set()
        self.last_physical=Counter()
        self.parent=None

    def open(self,c,stage,attempt):
        self.parent=c;self.stage=stage;self.routes={};self.attempt=attempt
        self.predictions=[];self.idx=len(self.stages)+1
        self.stages.append(dict(parent=c.root.name,stage=stage,index=attempt))
        report=c.reports[stage]
        for k,rows in constraints.groups(report).items():
            if k not in self.work.modules:continue
            self.assign(k,rows)
        if stage not in ('draft','final'):
            graph=getattr(c,'v08_graph',{})
            for k,rows in constraints.physical(report,graph,self.work.modules).items():
                self.assign(k,rows,3 if any(constraints.structural(v)for v in rows) else 1,'contact or packing')
            self.job.event('repair.diagnose',stage=stage,parent=c.root.name,issues=len(report.get('issues',[])))

    def stalls(self,k,rows):
        return max((self.failed[constraints.key(k,r)]for r in rows),default=0)

    def assign(self,k,rows,level=None,reason=''):
        n=self.stalls(k,rows)
        self.routes[k]=dict(rows=rows,level=level or constraints.classify(rows,n),stalls=n,reason=reason)

    def prepare(self,review,plan,scene):
        try:
            calibrated,effects=constraint_solver.align(review,plan,scene,{k:v['rows']for k,v in self.routes.items()})
        except (ArithmeticError,ValueError,KeyError,TypeError,IndexError)as ex:
            self.job.event('repair.conservative',detail=clean(str(ex))[:180]);return deepcopy(review)
        self.predictions=effects
        return calibrated

    def visual(self,requests,moved,applied,tuning,exposure):
        for k in set(requests)|set(self.routes):
            rows=list(requests.get(k,[])) or self.routes.get(k,{}).get('rows',[])
            if not rows:continue
            prior=self.routes.get(k,{}).get('rows',[])
            if any(constraints.structural(x)for x in prior):rows=rows+[x for x in prior if x not in rows]
            def handled(row):
                m=row.get('metric')
                if m=='position' or row.get('remedy')=='placement':return k in moved
                if m=='finish' or row.get('remedy')=='finish':return k in applied or (k=='shell' and bool(tuning))
                return m=='lighting' and (abs(exposure)>.001 or bool(tuning))
            n=self.stalls(k,rows)
            level=constraints.classify(rows,n,all(map(handled,rows)))
            if n>=1 and k in requests and level==2 and self.routes.get(k,{}).get('level')==2:
                # A numeric request already attempted on this exact issue must escalate.
                if any(('param',constraints.key(k,r)) in self.proposed for r in rows):level=3
            self.assign(k,rows,level,'bounded controls' if level==1 else 'local repair')
            if level==1:
                self.job.event('repair.applied',module=k,level=1,kind='placement or finish',stage=self.stage)
        if abs(exposure)>.001 or self.predictions or tuning:
            self.job.event('repair.controls',level=1,exposure_ev=round(exposure,5),fit=self.predictions,fields=list(tuning))

    def numeric(self,k,rows,pics,issues=()):
        rec=self.routes.get(k)
        if not rec or rec['level']!=2 or k not in self.work.codes:return False
        # Numeric edits cannot add missing parts or change the joint structure.
        if any(constraints.structural(x) for x in rows):
            rec['level']=3;return False
        before=self.work.codes[k];old_size=list(self.work.module(k)['size'])
        try:
            code=parameter_repair.propose(self.work,k,before,rec['rows'],pics,issues)
            for row in rec['rows']:self.proposed.add(('param',constraints.key(k,row)))
        except (ValueError,ArithmeticError,KeyError,TypeError,SyntaxError,RemoteError,OSError,HTTPException,Hold)as e:
            code=None;rec['error']=clean(str(e))[:160]
        if not code:
            rec['level']=3;rec['reason']='insufficient or invalid parameters'
            self.job.event('repair.escalate',module=k,from_level=2,to_level=3,reason=rec['reason'])
            return False
        self.work.compile(k,code,'bounded parameter correction')
        self.job.event('repair.applied',module=k,stage=self.stage,level=2,kind='typed literals',
                       changed=self.work.codes[k]!=before or old_size!=list(self.work.module(k)['size']))
        return True

    def physics(self,k,issues,images):
        keys=[(r.get('kind'),r.get('a'),r.get('b'),r.get('joint'))for r in issues]
        signature=digest([k,sorted(keys,key=str)])
        self.last_physical[signature]+=1
        if self.last_physical[signature]>1 or any(r.get('trial')or r.get('kind')not in ('OBB','MESH') for r in issues):
            return False
        rows=[dict(metric='clearance',target=constraints.collision_id(x))for x in issues]
        self.assign(k,rows,2,'measured clearance')
        return self.numeric(k,rows,images,issues)

    def local(self,k,old,sc,issues,attempt,text):
        if not sc or not issues or not all(i.get('kind')in ('OBB','MESH') for i in issues):return None
        try:
            if attempt==0:
                code,action=constraint_solver.separate(old,issues,self.work.module(k),sc)
                if code:
                    self.job.event('repair.local',module=k,level=1,detail=action)
                    return code
            if attempt>0 or k=='shell':return None
            code=parameter_repair.propose(self.work,k,old,[dict(metric='clearance')],(),issues,text)
            if code:self.job.event('repair.local',module=k,level=2)
            return code
        except (ArithmeticError,ValueError,KeyError,TypeError,SyntaxError,RemoteError,OSError,HTTPException,Hold)as e:
            self.job.event('repair.conservative',module=k,detail=clean(str(e))[:140])
            return None

    def persist(self):
        dump(self.job.root/'repair_history.json',self.stages)

    def submitted(self):
        record=self.stages[-1];record['decisions']=deepcopy(self.routes)
        record['predicted']=self.predictions
        self.persist()

    def close(self,child,better):
        result=repair_evaluator.compare(self.parent,child,self.stage,self.routes,better)
        for entry in result['effects']:
            if entry.get('deferred'):continue
            k=entry['issue']
            if entry['improved'] and not result['reject']:self.failed[k]=0
            else:self.failed[k]+=1
        self.stages[-1]['result']=result
        self.persist()
        self.job.event('repair.evaluated',revision=child.root.name,stage=self.stage,improved=sum(r['improved'] for r in result['effects']),
                       regressed=result['regressions'],eligible=not result['reject'],better=bool(better))
        return not result['reject']

    def discarded(self,reason):
        if not self.stages:return
        self.stages[-1]['discarded']=reason
        for k,route in self.routes.items():
            for row in route['rows']:self.failed[constraints.key(k,row)]+=1
        self.persist()
