"""One bounded numeric proposal. Source edits and modelling remain separate."""
from .brain import obj,array,NUM,TEXT
from .common import encode,clean
from .editable_parameters import slots,apply
from .dependency_graph import digest


def choose(code,rows,module,issues=()):
    # Restrict the request to a small, task-related subset of named slots.
    fields={r.get('metric','') for r in rows}
    wanted={r.get('target','')for r in rows}-{'','primary'}
    hits={x.get(k,'').removeprefix(module+'_')for x in issues for k in ('a','b','joint')if isinstance(x.get(k),str)}
    wanted|=hits
    program=slots(code);pairs=[]
    for p in program.values():
        f=p['field'];kind=f.split('.')[0]
        match=any(t and t.lower()in f.lower()for t in wanted)
        if fields and kind=='material'and not fields&{'finish','lighting'}:continue
        if kind!='material' and fields and fields<={'finish','lighting'}:continue
        if kind=='material'and issues:continue
        if kind=='joint'and not issues and not fields&{'joint','hinge','position','pose'}:continue
        if issues and not match:continue
        priority=5*int(match)+2*int(kind in ('joint','body'))+int('span_'+f[-1] in fields)
        pairs.append((-priority,p['span'][0],p))
    best=sorted(pairs)[:32]
    return {p['id']:p for _,_,p in best}

def propose(studio,k,code,rows,images=(),issues=(),detail=''):
    allowed=choose(code,rows,k,issues)
    m=studio.module(k)
    if k!='shell' and not issues and m.get('binding')!='opening':
        for r in rows:
            metric=r.get('metric','')
            if r.get('target','primary')!='primary' or metric not in ('span_x','span_y','span_z'):continue
            axis='xyz'.index(metric[-1]);v=m['size'][axis]
            if v<=.005:continue
            ident='assembly_'+metric
            allowed[ident]=dict(id=ident,field='module.size.'+metric[-1],value=v,
                                min=round(max(.85*v,v-.15),6),max=round(min(1.15*v,v+.15),6),axis=axis)
    if not allowed:return None
    values=[[p['id'],p['field'],p['value'],p['min'],p['max']] for p in allowed.values()]
    m=studio.module(k)
    schema=obj(edits=array(obj(id=dict(type='string',enum=list(allowed)),value=NUM),0,6),reason=TEXT)
    prompt="""Propose the smallest numerical correction to this individual 3D assembly. No source code.
Rows are [id, field, current, low, high]. Distances are metres, in local axes. Keep all supports,
contacts, collision shapes, opening range, moving parts, surface construction and silhouette.
Only edit entries demonstrably relevant to the defect. Never substitute an unrelated parameter.
Return edits=[] if a safe change needs other numbers, geometry or more context.
""" + encode(dict(owner=k,title=m.get('title'),size=m.get('size'),evidence=rows[:4],
                   measured=issues[:3],context=detail[:380],parameters=values))
    pics=[(s,p,min(760,w))for s,p,w in list(images)[:2] if p.is_file()]
    studio.job.event('repair.request',level=2,module=k,slots=len(allowed),source=digest(code))
    rep=studio.brain.ask('edit_param_'+k[:48],prompt,pics,schema,effort='low',tokens=850,attempts=1)
    if not rep['edits']:return None
    edits=rep['edits']
    if len({e['id']for e in edits})!=len(edits):raise ValueError('duplicate parameter')
    dims=list(m['size']);local=[]
    for e in edits:
        p=allowed[e['id']];v=e['value']
        if type(v)not in (int,float)or not p['min']<=v<=p['max']:raise ValueError('illegal value')
        if 'axis'in p:dims[p['axis']]=round(v,6)
        else:local.append(e)
    out=apply(code,allowed,local)if local else code
    if out==code and dims==list(m['size']):return None
    if dims!=list(m['size']):m['size']=dims
    changes=[dict(field=allowed[e['id']]['field'],before=allowed[e['id']]['value'],after=e['value'])for e in rep['edits']]
    studio.job.event('repair.proposal',level=2,module=k,delta=changes,reason=clean(rep['reason'])[:220])
    return out
