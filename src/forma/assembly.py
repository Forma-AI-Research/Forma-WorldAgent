"""Untrusted program -> restricted scene data. All publishing code runs outside the sandbox."""
import re, math, os, json, sys, shutil
import numpy as np
from pathlib import Path
from .common import BASE,HERE,Job,stem,require,atomic,read,encode,dump,sha
def execute(job,module,code,room,dest):
    src=dest/'input'
    src.mkdir(parents=True,exist_ok=False)
    dump(src/'params.json',dict(id=stem(module['id']),origin=module['origin'],yaw=module['yaw_deg'],room=room,seed=239,
             open_program=bool(module.get('open_program')),size=module.get('size')))
    atomic(src/'build.py',code)
    bwrap=BASE/'.runtime/lib/usr/bin/bwrap'
    if not bwrap.exists():bwrap=Path('/usr/bin/bwrap')
    # Expose only the Conda interpreter and standard library to object programs.
    prefix=Path(sys.prefix)
    cmd=[bwrap,'--die-with-parent','--new-session','--unshare-all','--clearenv','--cap-drop','ALL',
         '--ro-bind','/usr','/usr','--symlink','usr/lib','/lib','--symlink','usr/lib64','/lib64','--symlink','usr/bin','/bin',
         '--proc','/proc','--dev','/dev','--tmpfs','/tmp','--ro-bind',HERE/'kit.py','/kit.py',
         '--ro-bind',src,'/work','--chdir','/work','--setenv','LANG','C.UTF-8',
         '--ro-bind',prefix/'bin/python3.13','/runtime/bin/python3.13',
         '--ro-bind',prefix/'lib/python3.13','/runtime/lib/python3.13',
         '--tmpfs','/runtime/lib/python3.13/site-packages',
         '/runtime/bin/python3.13','-I','-S','-B','/kit.py']
    rc,f=job.process('sandbox_'+module['id'],cmd,cwd=dest,fail=False,timeout=20)
    if rc:raise ValueError(f.read_text(errors='replace')[-1600:])
    require(f.stat().st_size<=32*1024**2,'module result too large')
    data=read(f)
    validate(data,module)
    dump(dest/'compiled.json',data)
    return data
def validate(d,module):
    require(0<len(d['bodies'])<=180,'invalid body count')
    require(sum(len(b['vis']) for b in d['bodies'])<=4800,'too many shapes')
    names=set()
    def check_position(v):
        p=np.array(v,float)
        require(p.shape==(3,) and np.isfinite(p).all() and abs(p).max()<80,'invalid position')
    def check_rotation(R):
        R=np.array(R,dtype=float)
        require(R.shape==(3,3) and np.allclose(R@R.T,np.eye(3),atol=1e-6) and np.linalg.det(R)>.999,'invalid rotation')
    for v in d['materials']:
        stem(v['name'])
        require(re.fullmatch('#[a-fA-F0-9]{6}',v['color']),'bad colour')
    for b in d['bodies']:
        n=stem(b['id'])
        require(n not in names and n.startswith(module['id']+'_'),'duplicate or out of scope '+n)
        check_position(b['p']);check_rotation(b['R'])
        require(b['vis'] and 0<=b['mass']<=2000,n+' must have visible geometry and valid mass')
        if b['mass']>0:require(len(b['shapes'])>0,n+' has no collision proxy. Add an explicit proxy() or use col=True')
        if module['mode']=='movable':require(b['mass']>0,n+' is part of mobile module and must be dynamic')
        if b['joint']:
            j=b['joint']
            require(j['parent'] in names and j['type'] in ('hinge','slide'),'invalid joint hierarchy')
            require(abs(np.linalg.norm(j['axis'])-1)<1e-5 and j['low']<=0<=j['high'],'invalid travel')
            check_position(j['pivot'])
        names.add(n)
        for v in b['shapes']+b['vis']:
            check_position(v['c']);check_rotation(v['R'])
            require(len(v['s'])==3 and 0<min(v['s'])<=max(v['s'])<60,'invalid part size')
            if 't' in v:
                stem(v['mat'])
                require(v['t'] in ('box','cyl','mesh','ball','soft','tube','text','ring'),'unsupported primitive')
    return d
def by_id(scene):return {b['id']:b for b in scene['bodies']}
def ext(b,shape):
    q=np.asarray(b['R'])
    p=b['p']+q@shape['c']
    r=abs(q@shape['R'])@(np.array(shape['s'])*.5)
    return p-r,p+r
def bounds(bs):
    boxes=[ext(b,s) for b in bs for s in b['shapes']]
    if not boxes:return None
    lo,hi=zip(*boxes)
    return np.min(lo,axis=0),np.max(hi,axis=0)
def bearing_height(parts,parent,panel):
    """Lowest overlapping part in XY, including rotated support footprints.

    A hanging edge that runs beside a support is not the resting surface. All
    solids are retained for collision and clearance checks. A real overlap
    still participates, even if it is on a downward return.
    """
    def plane(b,s):
        r=np.array(b['R'])
        return (r@s['c']+b['p'])[:2],(r@s['R'])[:2,:]*np.array(s['s'])*.5
    p,P=plane(parent,panel)
    bases=[]
    for b in parts:
        for shape in b['shapes']:
            q,Q=plane(b,shape)
            axes=np.vstack((P.T,Q.T))[:,::-1]*[1.,-1.]
            lengths=np.linalg.norm(axes,axis=1)
            usable=lengths>1e-10
            axes=axes[usable]/lengths[usable,None]
            span=abs(axes@P).sum(1)+abs(axes@Q).sum(1)
            if np.all(span-abs(axes@(p-q))>1.e-7):
                bases.append(float(ext(b,shape)[0][2]))
    return min(bases) if bases else None

def descriptor(bs):
    result={}
    for b in bs:
        pair=bounds([b])
        if pair is None:continue
        item=dict(min=pair[0].round(5).tolist(),max=pair[1].round(5).tolist(),mass=b['mass'])
        if b['joint']:
            j=b['joint'];item['joint']=[j['type'],j['parent'],j['low'],j['high']]
        result[b['id']]=item
    return result
def cover_soft_details(b):
    """Enclose attached tabs and piping boxes on a single convex cushion.
    A protruding small detail can otherwise pass through a wall on impact.
    Leave compound or intentionally articulated proxies to their author.
    """
    if b.get('padded_contact') or b['mass']<=0 or len(b['shapes'])!=1 or not any(v['t']=='soft' for v in b['vis']):return
    original=b['shapes'][0]
    if original.get('type')=='wheel':return
    center=np.array(original['c'],float);R=np.array(original['R'],float)
    half=.5*np.asarray(original['s'],float)
    lo,hi=-half,half.copy()
    for v in b['vis']:
        if v['t'] not in ('box','soft','cyl','ball'):continue
        pt=R.T@(np.array(v['c'])-center)
        ext=np.abs(R.T@v['R'])@np.array(v['s'])*.5
        extra=np.maximum(abs(pt)+ext-half,0)
        if extra.max()<=.00001 or extra.max()>min(.055,.36*half.max()):continue
        if np.any(abs(pt)-ext>half+.004):continue
        lo=np.minimum(lo,pt-ext);hi=np.maximum(hi,pt+ext)
    if np.max(hi-lo-2*half)<=1.e-6:return
    b['shapes']=[dict(original,c=(center+R@((lo+hi)/2)).tolist(),s=(hi-lo).tolist())]
    b['soft_detail_coverage']=dict(original=original,new_center=b['shapes'][0]['c'],new_size=b['shapes'][0]['s'])

def build(plan,modules,shifts=None,limit=None):
    scene=dict(room=plan['room'],camera=plan['camera'],palette=[],lights=[],bodies=[],placement_log=[],exposure=plan.get('exposure',0))
    mats={v['name']:v for v in plan['palette']}
    used=set()
    for k,mod in enumerate(plan['modules']):
        n=mod['id']
        if n not in modules:continue
        data=modules[n]
        for mat in data['materials']:
            if mat['name'] in mats and mats[mat['name']]!=mat:raise ValueError('material clash '+mat['name']+' use a unique id')
            mats[mat['name']]=mat
        scene['lights']+=[dict(light) for light in data['lights']]
        for original in data['bodies']:
            b=dict(original,p=list(original['p']),joint=dict(original['joint']) if original['joint'] else None)
            for v in b['vis']:
                used.add(v['mat'])
                if 'seam' in v:used.add(v['seam'])
            cover_soft_details(b)
            scene['bodies'].append(b)
        if n==limit:break
    require(not used-set(mats),'undefined materials: '+str(sorted(used-set(mats))))
    scene['palette']=[mats[n] for n in sorted(used)]
    items=by_id(scene)
    require(len(items)==len(scene['bodies']),'name collisions between modules')
    if shifts:
        for b in items.values():
            if b['root'] in shifts:b['p']=list(np.asarray(b['p'])+shifts[b['root']])
    def rest_groups():
        for b in items.values():
            if b['joint'] or b['mass']<=0:continue
            bs=[v for v in items.values() if v['root']==b['id']]
            bb=bounds(bs)
            yield b,bs,bb
    # Seat complete assemblies from low to high. A support surface can be any
    # horizontal structural panel. Explicit supports are resolved before children.
    groups=sorted(rest_groups(),key=lambda g:g[2][0][2])
    available={b['id'] for b in items.values() if not items[b['root']]['mass']}
    while groups:
        progressed=False
        for g in list(groups):
            root,bs,(lo,hi)=g
            support=root['support']
            if support not in ('floor','auto',None) and support not in available:
                if support not in items:raise ValueError('unknown support '+str(support))
                continue
            groups.remove(g);progressed=True
            available.update(b['id'] for b in bs)
            if support is None:continue
            base=lo[2];sups=[(0.,'floor')] if support in ('floor','auto') and abs(base)<.12 else []
            # A hand-authored compound may have downward returns without
            # being a fitted cushion. Only solids directly above a panel
            # can bear on that panel. Keep the original proxies for motion.
            for other in items.values():
                if other['id'] not in available or other['root']==root['id']:continue
                if support=='floor':continue
                if support!='auto' and other['id']!=support:continue
                for v in other['shapes']:
                    if abs((np.asarray(other['R'])@v['R'])[2]).max()<.99999:continue
                    a,z=ext(other,v)
                    dx=np.minimum(hi[:2],z[:2])-np.maximum(lo[:2],a[:2])
                    if min(dx)<=.0005:continue
                    # Never seat a load on the internal seam between slabs.
                    if other.get('padded_contact',{}).get('layers') and v is not other['shapes'][-1]:continue
                    span=.08 if support=='auto' else .24
                    if z[2]<base-span or z[2]>hi[2]+span:continue
                    # A single load can also be in the empty corner of a
                    # rotated panel's world-axis bounds. Test both footprints.
                    contact=bearing_height(bs,other,v)
                    if contact is None or abs(z[2]-contact)>span:continue
                    sups.append((float(z[2]+(base-contact)),other['id']))
            if not sups:continue
            level,sup=min(sups,key=lambda s:abs(base-s[0]))
            gap=.00035 if sup=='floor' else .00042
            offset=round(float(level+gap-base),8)
            if abs(offset)>.0000001:
                for b in bs:b['p'][2]=round(float(b['p'][2]+offset),8)
                scene['placement_log'].append(dict(body=root['id'],dz=offset,support=sup))
        if not progressed:raise ValueError('cyclic support dependencies')
    return scene
def summary(scene):
    dyn=[b for b in scene['bodies'] if b['mass']>0]
    return dict(bodies=len(scene['bodies']),dynamic=len(dyn),free=sum(not b['joint'] for b in dyn),joints=sum(bool(b['joint']) for b in dyn),
                hinges=sum(bool(b['joint']) and b['joint']['type']=='hinge' for b in dyn),
                slides=sum(bool(b['joint']) and b['joint']['type']=='slide' for b in dyn),
                colliders=sum(len(b['shapes']) for b in scene['bodies']),parts=sum(len(b['vis']) for b in scene['bodies']),
                materials=len(scene['palette']))
