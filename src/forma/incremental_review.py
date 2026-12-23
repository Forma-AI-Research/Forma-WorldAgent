"""Within-job equivalence checks and cross-stage motion diagnostics."""
from collections import Counter
import shutil
from .common import read,dump,sha,require

def contact_delta(a,b):
    if set(a)!=set(b) or any(a[k]!=b[k] for k in a if k!='bodies'):return []
    if len(a['bodies'])!=len(b['bodies']):return []
    changed=[]
    for x,y in zip(a['bodies'],b['bodies']):
        if x==y:continue
        left=x.copy();right=y.copy()
        p=left.pop('contact_profile',None);q=right.pop('contact_profile',None)
        if left!=right or p==q:return []
        changed.append(x['id'])
    return changed

def verify_reuse(root,proof):
    old=root.parent/proof['source']
    require(old.parent==root.parent and old.name<root.name,'bad reuse source')
    delta=contact_delta(read(old/'scene.json'),read(root/'scene.json'))
    require(delta and delta==proof['profiles'],'visible data changed')
    require(sha(old/'plan.json')==sha(root/'plan.json')==proof['plan'],'plan changed')
    for name,h in proof['assets'].items():
        require(sha(old/name)==h==sha(root/name),'changed appearance '+name)
    if proof.get('meter'):
        orig=read(old/'rtx_transfer.json')
        require(sha(old/'rtx_transfer.json')==proof['meter'] and
            dict(orig,scene=sha(root/'scene.json'))==read(root/'rtx_transfer.json'),'photometry changed')

def meter_ready(old):
    if not (old/'rtx_transfer.json').is_file():return False
    record=read(old/'rtx_transfer.json')
    return (record['scene']==sha(old/'scene.json') and record['mesh_index']==sha(old/'meshes.json')
            and record['target']==sha(old/'reference.png') and len(record['bracket'])==5
            and all((old/'rtx_meter'/r['file']).is_file() and
                    sha(old/'rtx_meter'/r['file'])==r['sha256'] for r in record['bracket']))

def reuse(work,parent,c,stage):
    if stage not in ('pilot','full') or not parent or not getattr(work.job,'accelerated',False):return
    if not work.plan.get('actions_frozen') or parent.contacts==c.contacts:return
    old=parent.root;root=c.root
    rev=parent.reports.get('final')
    if not rev or rev.get('unavailable') or old.parent!=root.parent:return
    delta=contact_delta(parent.scene,c.scene)
    if not delta or sha(old/'plan.json')!=sha(root/'plan.json'):return
    lock=read(old/'appearance_lock.json')
    for k,h in lock.items():
        f=old/k if k!='contract' else work.job.root/'analysis/interaction_contract.json'
        if not f.is_file() or sha(f)!=h:return
    if rev.get('reference_sha256')!=sha(work.photo) or rev.get('candidate_sha256')!=sha(old/'reference.png'):return
    for k in ('projection_check.json','coverage.json','lighting.json','enclosure.json'):
        if (root/k).exists()!=(old/k).exists():return
        if (root/k).exists() and read(root/k)!=read(old/k):return
    render=read(old/'render.json')
    if (render['mode']!='final' or render['mesh_index']!=sha(old/'meshes.json')
        or read(old/'blend_check.json')['sha256']!=sha(old/'scene.blend')):return
    names=['reference.png','top.png','scene.blend','blend_check.json','render.json','compute_final.json',
        'meshes.npz','meshes.json','textures.json','visual.json']
    if not all((old/k).is_file() for k in names):return
    patterns=['detail_*.png','detail_pairs.json','textures/*','surface_*','visibility.json']
    paths={old/k for k in names}
    for pat in patterns:paths.update(p for p in old.glob(pat) if p.is_file())
    paths.update(p for p in (old/'focus').rglob('*') if p.is_file())
    meter=meter_ready(old)
    if meter:paths.update(p for p in (old/'rtx_meter').rglob('*') if p.is_file())
    proof=dict(source=old.name,profiles=delta,plan=sha(root/'plan.json'),
               assets={str(p.relative_to(old)):sha(p) for p in sorted(paths)})
    if any((root/k).exists() for k in proof['assets']):return
    for k in proof['assets']:
        (root/k).parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(old/k,root/k)
    if meter:
        proof['meter']=sha(old/'rtx_transfer.json')
        dump(root/'rtx_transfer.json',dict(read(old/'rtx_transfer.json'),scene=sha(root/'scene.json')))
    verify_reuse(root,proof)
    dump(root/'appearance_reuse.json',proof)
    work.job.event('appearance.reused',revision=root.name,source=old.name,profiles=delta,
                   meter=meter,proof=sha(root/'appearance_reuse.json'))
    return old.name

def signature(x):
    if not x.get('a') or not x.get('b'):return
    return (*sorted((x['a'],x['b'])),x.get('joint') or '',x.get('unit') or '')

def conflicts(scan):
    # The same pair can report both proxy and triangle overlap.
    return {signature(x):x for group in ('initial','travel') for x in scan.get(group,[])
            if x.get('kind')=='OBB' and signature(x) and x.get('depth_m',0)>0}

def match(x,prior):
    k=signature(x)
    if k in prior:return [k]
    if x.get('kind')=='FORCE_TRAVEL':
        return [s for s in prior if s[2] and s[2]==x.get('id')]
    return []

def unchanged(before,after):
    # Only prune a measured, repeatable obstruction. Changed travel or
    # penetration, even a small improvement, must go to the normal checks.
    return bool(after) and all(before.get(k)==after.get(k)
              for k in ('first','last','unit','sample_count','deepest_at','depth_m','direction_move_b'))

class Repairs:
    def __init__(self,job):
        self.job=job
        self.count=Counter()
        self.pending=None
    def observe(self,c,stage,issues):
        self.pending=None
        if stage not in ('geometry','usd','pilot','full','migration'):return
        proxy=conflicts(read(c.root/'solids.json'))
        tracked=set();complete=True
        for x in issues:
            keys=match(x,proxy)
            if not keys:complete=False
            for k in keys:
                tracked.add(k)
                if self.count[k]:
                    x['earlier_obstruction']=dict(pair=k[:2],joint=k[2],previous_attempts=self.count[k],
                        depth=proxy[k]['depth_m'],first=proxy[k].get('first'),last=proxy[k].get('last'),
                        instruction='This obstruction survived a prior attempt. Change the interfering geometry, anchor or clearance. Preserve intended travel and the visible layout.')
        self.count.update(tracked)
        if tracked:
            self.job.event('repair.history',revision=c.root.name,stage=stage,
                           problems=[dict(key=k,count=self.count[k]) for k in sorted(tracked)])
        if tracked and complete:self.pending=(c,stage,{k:proxy[k] for k in tracked})
    def check(self,parent,c,stage,proxy):
        pending=self.pending;self.pending=None
        if not pending or pending[0] is not parent or pending[1]!=stage or parent.contacts!=c.contacts:return
        before=pending[2];after=conflicts(proxy)
        unchanged_keys=[k for k,x in before.items() if unchanged(x,after.get(k))]
        # Never remove a newly improved candidate because of a different recurring pair.
        repeated=len(unchanged_keys)==len(before)
        if repeated and len(conflicts(read(parent.root/'solids.json')))>len(after):repeated=False
        if repeated and stage in ('pilot','full','migration'):
            ids={name for k in before for name in k[:3] if name}
            def bodies(scene):return {b['id']:b for b in scene['bodies'] if b['id'] in ids}
            if bodies(parent.scene)!=bodies(c.scene):repeated=False
        proof=dict(source=parent.root.name,stage=stage,repeated=repeated,
                   comparisons=[dict(key=k,before=x,after=after.get(k)) for k,x in before.items()])
        dump(c.root/'preflight_repair.json',proof)
        self.job.event('repair.preflight',revision=c.root.name,source=parent.root.name,stage=stage,
                       unchanged=len(unchanged_keys),skipped=repeated,proof=sha(c.root/'preflight_repair.json'))
        if repeated:raise ValueError('same motion obstruction in corrected candidate: '+str(unchanged_keys[:3]))
