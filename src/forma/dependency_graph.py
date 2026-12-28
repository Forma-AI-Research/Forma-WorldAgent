"""Versioned scene dependencies. Edges point from a provider to its consumers."""
from collections import defaultdict,deque
from itertools import combinations
import hashlib,json
import numpy as np

LEVEL=('REUSE','RECHECK','REASSEMBLE','REBUILD')
def digest(data):
    return hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()

def planned(plan):
    edges=set()
    def edge(a,b,k):
        if a and b and a!=b:edges.add((a,b,k))
    mods=plan['modules']
    for m in mods:
        k=m['id']
        edge('camera',k,'projection')
        edge('environment',k,'light')
        if m.get('wall','free')!='free':
            edge('shell',k,'wall')
        if m.get('ground'):edge('shell',k,'support')
        for n in m.get('loose',[])+m.get('installed',[]):
            edge(k,k+'_'+n,'component')
        for a in m.get('actions',[]):
            edge(k+'_'+a['parent'],k+'_'+a['child'],'joint')
            edge(k+'_'+a['child'],k,'sweep')
        for r in m.get('relations',[]):
            edge(r['provider'],k,r['kind'])
        for mat in m.get('materials',[]):edge('material:'+str(mat),k,'material')
    boxes={}
    for m in mods[1:]:
        c=np.asarray(m['origin'],float);s=np.asarray(m['size'],float)
        t=np.deg2rad(m['yaw_deg']);r=np.abs([[np.cos(t),np.sin(t)],[np.sin(t),np.cos(t)]])@s[:2]/2
        boxes[m['id']]=(c-np.r_[r,0.],c+np.r_[r,s[2]])
    for a,b in combinations(boxes,2):
        l,h=boxes[a];p,q=boxes[b]
        if np.max(np.maximum(l-q,p-h))<.18:
            edge(a,b,'adjacent');edge(b,a,'adjacent')
    return dict(nodes=[m['id'] for m in mods],edges=sorted(edges),phase='plan')

def actual(plan,scene,sets):
    graph=planned(plan)
    edges={tuple(e) for e in graph['edges'] if e[2] not in ('adjacent','sweep')}
    owners={b['id']:b['module'] for b in scene['bodies']}
    def link(x,y,k):
        if x!=y:
            edges.add((x,y,k))
            a,b=owners.get(x,x),owners.get(y,y)
            if a!=b:edges.add((a,b,k))
    for b in scene['bodies']:
        n=b['id'];k=b['module']
        edges.add((k,n,'component'))
        if b.get('joint'):link(b['joint']['parent'],n,'joint')
        sup=b.get('support')
        if sup in owners:link(sup,n,'support')
        if sup=='floor':link('shell',n,'support')
        for v in b['vis']:
            for key in ('mat','seam'):
                if key in v:link('material:'+v[key],n,'material')
    for r in scene.get('placement_log',[]):
        if r.get('body')in owners and r.get('support')in owners:link(r['support'],r['body'],'support')
    for light in scene.get('lights',[]):
        name='light:'+light['name']
        for k in graph['nodes']:edges.add((name,k,'light'))
    parts={}
    for k,rows in sets.items():
        offset=np.asarray(plan['placement_fit']['offsets'].get(k,[0.,0.]))
        for c,r,U,stroke,bid in rows:
            ext=np.r_[abs(U)@r[:2],r[2]]
            pos=c+np.r_[offset,0.]
            parts.setdefault(k,[]).append((pos-ext,pos+ext,stroke,bid))
    for a,b in combinations(parts,2):
        for l,h,t,x in parts[a]:
            for p,q,u,y in parts[b]:
                if t and u:continue
                if max(l[0]-q[0],p[0]-h[0],l[1]-q[1],p[1]-h[1],l[2]-q[2],p[2]-h[2])<(.045 if t or u else .15):
                    kind='sweep' if t or u else 'adjacent'
                    link(x,y,kind);link(y,x,kind)
    return dict(nodes=graph['nodes'],owners=owners,edges=sorted(edges),phase='assembly')

def impact(graph,seeds):
    """Strong transforms cascade. Neighbour checks stop at the first boundary."""
    adjacency=defaultdict(list)
    for a,b,k in graph['edges']:adjacency[a].append((b,k))
    state=defaultdict(int)
    q=deque(seeds.items())
    while q:
        key,rank=q.popleft()
        # Multiple paths can reach an object. Keep the strongest required action.
        if state[key]>=rank:continue
        state[key]=rank
        owner=graph.get('owners',{}).get(key)
        if owner and state[owner]<rank:q.append((owner,rank))
        for peer,relation in adjacency[key]:
            if relation in ('joint','wall','support','component'):
                q.append((peer,min(2,rank)))
            elif rank>=2 or key.startswith(('light:','material:')) or key in ('camera','environment'):
                q.append((peer,1))
    return {k:LEVEL[state[k]] for k in graph['nodes']}

def snapshot(studio):
    plan=studio.plan
    result={'camera':digest(plan['camera']),'room':digest(plan['room']),
            'finishes':{k:digest(v)for k,v in plan.get('finishes',{}).items()},
            'environment':digest([plan.get(k)for k in ('exposure','rtx_factor','illumination')]),'subjects':{}}
    for m in plan['modules']:
        k=m['id']
        result['subjects'][k]=[digest([studio.codes.get(k),m['size'],studio.versions.get(k)]),
            digest([m['origin'],m['yaw_deg'],m['wall'],m.get('wall_gap'),m.get('box'),
                    *[plan.get(field,{}).get(k) for field in ('goal_xy','local_fit','margins')]])]
    result['packing']=digest([plan.get('clearances'),plan.get('joint_fit')])
    return result

def changes(old,new):
    seeds={}
    for k,x in new['subjects'].items():
        before=old.get('subjects',{}).get(k)
        if not before or x[0]!=before[0]:seeds[k]=3
        elif x!=before:seeds[k]=2
    for k in ('camera','environment'):
        if old.get(k)!=new[k]:seeds[k]=2
    for k in set(old.get('finishes',{}))|set(new['finishes']):
        if old.get('finishes',{}).get(k)!=new['finishes'].get(k):seeds['material:'+k]=2
    if old.get('room')!=new['room']:seeds['shell']=3
    if old.get('packing')!=new['packing']:
        for k in new['subjects']:seeds.setdefault(k,2)
    return seeds
