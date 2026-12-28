"""Issue history outlives candidate rollback. Proof uses compiled geometry, not code diffs."""
from collections import defaultdict
from copy import deepcopy
import numpy as np
from .common import dump,encode,read,sha,sha_bytes
from .replanning import primary,target_name
from .clearance import cloud
from .fitting import turn

METRICS=('identity','span_x','span_y','span_z','profile','pose','position','detail',
         'construction','finish','lighting')
BANDS=('whole','lower','middle','upper')

def unpack(m,row):
    target=target_name(m,row.get('target','primary')) or 'primary'
    metric=row.get('metric') or dict(finish='finish',placement='position',lighting='lighting',
                                    opened='construction').get(row.get('remedy'),'profile')
    band=row.get('band','whole')
    if primary(m,target):target='primary'
    if metric in ('identity','position','lighting'):band='whole'
    return target,metric,band

def issue(m,row):
    return '/'.join([m['id'],*unpack(m,row),row.get('field','')]).rstrip('/')

def signature(data):
    return sha_bytes(encode(data).encode())[:20]

def extract(sc,m):
    """Cache per-primitive bounds in the local frame, keeping separate named branches."""
    owner=m['id'];prefix=owner+'_'
    R=turn(m.get('yaw_deg',0))
    parts=[]
    for b in sc['bodies']:
        if b['module']!=owner:continue
        rot=np.array(b['R']).T@R
        origin=(np.array(b['p'])-m['origin'])@R
        root=b.get('root',b['id']).removeprefix(prefix)
        body=b['id'].removeprefix(prefix)
        for v in b['vis']:
            if v['t']=='text':continue
            local=cloud(dict(id=b['id'],vis=[v],shapes=[]))@rot+origin
            lo=local.min(0);hi=local.max(0)
            # The measured identity ignores material-only changes, code formatting,
            # requested dimensions and edits to other bodies on the same support.
            form={k:w for k,w in v.items() if k not in ('mat','grain','piece')}
            parts.append((body,root,v.get('piece'),lo,hi,v.get('mat'),signature(form),b['R'],b['p']))
    return parts

def measure(sc,m,row,parts,projection):
    name,metric,band=unpack(m,row)
    if metric=='lighting':
        lights=[sc.get(k) for k in ('lights','sky_gain','sky_color','exposure','lens_scatter')]
        return dict(value=signature(lights),kind='lights')
    roots=m.get('primary',[])
    members=[p for p in parts if ((not roots or p[1] in roots) if name=='primary'
                                  else p[0]==name or p[2]==name)]
    if not members:return dict(value=None,kind='absent')
    if band!='whole':
        z=min(p[3][2] for p in members)
        h=max(p[4][2] for p in members)-z
        lo,hi={'lower':(0,.33),'middle':(.33,.67),'upper':(.67,1)}[band]
        members=[p for p in members if p[4][2]>=z+lo*h and p[3][2]<=z+hi*h]
    if not members:return dict(value=None,kind='absent')
    lower=np.min([p[3] for p in members],axis=0)
    upper=np.max([p[4] for p in members],axis=0)
    size=(upper-lower).round(5).tolist()
    center=((upper+lower)*.5).round(5)
    result=dict(size_m=size,primitives=len(members))
    if metric.startswith('span_'):
        i='xyz'.index(metric[-1])
        return dict(result,kind=metric,value=size[i])
    if metric=='finish':
        used=[p[5] for p in members]
        names=set(used)
        palette=[v for v in sc.get('palette',[]) if v['name'] in names]
        return dict(result,kind='finish',value=signature([used,palette]))
    if metric=='position':
        world=np.asarray(m['origin'])+turn(m['yaw_deg'])@center
        record=projection.get(m['id'],{}).get(name,{})
        if record.get('actual') and record.get('goal'):
            result['error']=round(float(np.mean(abs(np.subtract(record['actual'],record['goal'])))),3)
        return dict(result,kind='center_m',value=world.round(5).tolist())
    # Ignore translation of this entire owner for contour and identity.
    origin=members[0][8]
    physical=sorted((p[0],p[6],p[7],np.subtract(p[8],origin).round(6).tolist()) for p in members)
    return dict(result,kind='visible_geometry',value=signature(physical))

def change(before,after):
    if before['kind']!=after['kind']:return True
    if before['kind'].startswith('span_'):
        return abs(before['value']-after['value'])>=.0001
    if before['kind']=='center_m':
        return bool(np.linalg.norm(np.subtract(before['value'],after['value']))>=.0001)
    return before['value']!=after['value']

def improved(before,after):
    return ('error' in before and 'error' in after and
            before['error']-after['error']>max(.5,.12*before['error']))

class Journal:
    def __init__(self,job):
        self.job=job
        self.reviews={}
        self.history=defaultdict(list)
        self.pending=None
        self.serial=0

    def hints(self):
        # Provide measurement keys only. Prior verdicts must not drive the new score.
        return [k for k,v in self.history.items() if v[-1]['step']==self.serial][:12]

    def observe(self,root,sc,plan,review):
        self.serial+=1
        base=self.pending or {}
        self.pending=None
        modules={m['id']:m for m in plan['modules']}
        rows={}
        for row in review['findings']:
            m=modules.get(row['module'])
            if m:rows.setdefault(issue(m,row),row)
        watched=base.get('watch',{})
        proj=read(root/'projection_check.json') if (root/'projection_check.json').exists() else {}
        cache={}
        records={};results={}
        for key,row in {**watched,**rows}.items():
            k=row['module'];m=modules[k]
            if k not in cache and row.get('metric')!='lighting':cache[k]=extract(sc,m)
            reading=measure(sc,m,row,cache.get(k,[]),proj)
            if key in watched:
                before=self.reviews[base['parent']][key]['measured']
                results[key]=dict(before=before,after=reading,changed=change(before,reading),
                                  reported_again=key in rows,improved_metric=improved(before,reading))
            if key not in rows:continue
            hist=self.history[key]
            last=hist[-1] if hist and self.serial-hist[-1]['step']<=2 else None
            streak=last['stalled']+1 if last and not improved(last['measured'],reading) else 0
            # A new renderer's failure to mention an item isn't proof it was fixed.
            record=dict(row=row,measured=reading,step=self.serial,revision=root.name,
                        occurrences=1+(last['occurrences'] if last else 0),stalled=streak)
            if key in results:record['changed']=results[key]['changed']
            records[key]=record
            hist.append(record)
        self.reviews[root.name]=records
        path=root/'feedback.json'
        dump(path,dict(revision=root.name,parent=base.get('parent'),observations=records,
                       effects=results,assigned=base.get('assigned',[])))
        self.job.event('feedback.measured',revision=root.name,parent=base.get('parent'),
             recurring=[k for k,v in records.items() if v['stalled']],
             unchanged=[k for k,v in results.items() if not v['changed']],
             checked=len(results),sha256=sha(path))

    def prioritize(self,root,plan,findings):
        """Promote for scheduling only. Never change a judge's severity or PASS."""
        modules={m['id']:m for m in plan['modules']}
        result=[]
        for row in findings:
            m=modules.get(row['module'])
            if not m:continue
            key=issue(m,row)
            src=self.reviews.get(root.name,{}).get(key)
            latest=self.history.get(key,[None])[-1]
            f=dict(row)
            if src and latest and self.serial-latest['step']<=1:
                # On rollback keep recurrence, but measure against this actual parent.
                debt=latest['stalled']
                if debt:
                    f.update(debt=debt,original_severity=f['severity'])
                    if f['severity']=='minor':f['severity']='major'
                    val=src['measured']
                    f['watch']=[key,val.get('size_m'),val.get('error')]
                    if latest.get('changed') is False:f['prior_effect']='watched parameter unchanged'
            result.append(f)
        return result

    def assigned(self,root,keys):
        watch={key:s['row'] for key,s in self.reviews.get(root.name,{}).items()
               if s['row']['module'] in keys}
        self.pending=dict(parent=root.name,watch=deepcopy(watch),assigned=sorted(keys))
