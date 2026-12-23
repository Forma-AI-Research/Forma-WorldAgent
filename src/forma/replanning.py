"""Revisable visual hypotheses with stable simulation identities."""
from copy import deepcopy
from http.client import HTTPException
import re
import numpy as np
from PIL import Image
from .brain import INT,TEXT,RemoteError,array,enum,obj,vec
from .common import Hold,clean,dump,encode,read,sha

READING=obj(items=array(obj(slot=INT,category=TEXT,cues=array(TEXT,0,4),
             structure=TEXT,confidence=enum('clear','uncertain')),0,6))
# A plan can concern the whole primary, a single body, or one named subassembly.
# Coordinates and axis order have the same meaning as the author's w,d,h.
REPLANS=array(obj(module=TEXT,target=TEXT,category=TEXT,structure=TEXT,
                  size_m=vec(),add_piece=TEXT,evidence=TEXT,
                  confidence=enum('clear','uncertain')),0,3)
GUIDE="""
Inspect the SOURCE again without assuming the inventory names are correct. IDs are handles. If a visible item was misidentified, flag identity and supply a replan. Replans [] unless source evidence contradicts a category, construction or a primary size prior. At most 3, only strong discrepancies. Give target (exact local name or primary), observations and revised construction, in concise English. Use category="" if unchanged. size_m is corrected absolute local [width,depth,height] in metres, 0 on every unchanged or unobservable axis. For a prop/branch only, this describes the part, never its owner. add_piece="" except for an omitted distinct structural branch on a named root (give a fresh short ASCII id). No invented contents, new motions or speculative changes. A replan needs a matching finding. Preserve uncertain alternatives as uncertain. Judge sizes from the true contour at the affected height. A whole bounding box is unreliable for sparse shapes.
"""

def blind_read(brain,photo,folder):
    """One small, independent request. Never send disputed names or earlier text."""
    path=folder/'overview.json'
    if not path.is_file():return []
    from .source_details import card
    rows=read(path)['rows']
    if not rows:return []
    try:
        with Image.open(photo) as im:
            _,image,side=card(im,rows,folder/'slots.png',2,anonymous=True)
        prompt="""Each numbered photograph centers on a separate item. For each slot describe visible cues first, then identify the item and the construction that best explains its visible form. Consider alternative interpretations of recesses, markings, grips, reflections and occlusions. Use uncertain for ambiguous evidence. No brands, no guessed hidden details. English. Each cue <=12 characters, structure <=38."""
        ans=brain.ask('independent_details',prompt,[('Numbered source crops',image,side)],READING,
                      effort='low',tokens=1460)
        records=[]
        for slot,row in enumerate(rows,1):
            options=[v for v in ans['items'] if v['slot']==slot]
            if len(options)!=1:continue
            v=options[0]
            cues=list(dict.fromkeys(x.strip()[:72] for x in v['cues'] if x.strip()))
            records.append(dict(module=row['owner'],target=row['part'],slot=slot,
                        category=v['category'].strip()[:80],structure=v['structure'].strip()[:180],
                        cues=cues,clear=bool(v['confidence']=='clear' and v['category'].strip()
                                        and v['structure'].strip() and len(cues)>=2)))
        report=folder/'independent.json'
        dump(report,dict(source=sha(photo),image=sha(image),records=records))
        brain.job.event('recognition.independent',count=len(records),clear=sum(x['clear'] for x in records),
                        sha256=sha(report))
        return records
    except (ValueError,KeyError,TypeError,Hold,RemoteError,OSError,HTTPException) as err:
        brain.job.event('recognition.unavailable',reason=clean(str(err))[:200])
        return []

def seed(modules,records):
    owners={m['id']:m for m in modules}
    for r in records:
        m=owners.get(r['module'])
        if not m or r['target'] not in m.get('details',{}) or not r['clear']:continue
        m.setdefault('interpretations',{})[r['target']]=dict(category=r['category'],
            structure=r['structure'],evidence=r['cues'],source='independent_crop')

def targets(m):
    return {'primary',*m.get('loose',()),*m.get('installed',()),
            *(a['child'] for a in m.get('actions',())),*(a['name'] for a in m.get('structures',()))}

def target_name(m,name):
    prefix=m['id']+'_'
    name=name.strip()
    if name not in targets(m) and name.startswith(prefix):name=name[len(prefix):]
    if name==m['id'] and name not in targets(m):name='primary'
    return name if name in targets(m) else None

def primary(m,name):
    return name=='primary' or m.get('primary')==[name]

def propose(m,row):
    """Prepare a change without mutating any candidate. Refuse ambiguous bindings."""
    if (m['id']=='shell' or row.get('module')!=m['id'] or row.get('confidence')!='clear'
        or not row.get('evidence','').strip()):return
    name=target_name(m,row.get('target',''))
    if not name:return
    category=row.get('category','').strip()[:80]
    structure=row.get('structure','').strip()[:240]
    piece=row.get('add_piece','').strip()
    size=np.asarray(row.get('size_m',[0.,0.,0.]),float)
    if size.shape!=(3,) or not np.isfinite(size).all() or (size<0).any():return
    if not (category or structure or size.any()):return
    main=primary(m,name)
    prior=np.array(m['size'],float)
    if main:
        # Trust region for a single new measurement, never a minimum capacity.
        revised=np.where(size>0,np.clip(size,.68*prior,1.4*prior),prior).round(5)
        if np.any(revised<=0):return
    elif (size>max(prior)*2).any():return
    updated=deepcopy(m)
    if piece:
        if (not structure or name not in m.get('loose',[])+m.get('installed',[])
                or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,23}',piece) or piece in targets(m)):return
        updated.setdefault('structures',[]).append(dict(module=m['id'],parent=name,
                      name=piece,basis='observed',description=structure))
    elif structure:
        for part in updated.get('structures',[]):
            if part['name']==name:part['description']=structure
    if main:updated['size']=revised.tolist()
    if category and main:updated['title']=category
    overrides=updated.setdefault('interpretations',{})
    key=piece or name
    new=dict(overrides.get(key,{}),source='visual_review',evidence=row['evidence'][:200])
    if category:new['category']=category
    if structure:new['structure']=structure
    if size.any():new['size_m']=updated['size'] if main else size.tolist()
    overrides[key]=new
    return updated

def bind_findings(plan,rev):
    """Give every clear replan a concrete, measurable target in the review."""
    mods={m['id']:m for m in plan['modules']}
    for item in rev.get('replans',[]):
        m=mods.get(item['module'])
        if not m or not propose(m,item):continue
        target=target_name(m,item['target'])
        def same(row):
            n=target_name(m,row.get('target',''))
            return (row['module']==m['id'] and
                    (n==target or primary(m,target) and primary(m,n)))
        affected=[row for row in rev['findings'] if same(row)]
        if item['category'] and any(r.get('metric')=='identity' for r in affected):
            for f in affected:
                if f.get('metric')=='identity' and f['severity']=='minor':f['severity']='major'
        if affected:continue
        axes=[i for i,v in enumerate(item['size_m']) if v>0]
        metric='identity' if item['category'] else ('span_'+'xyz'[axes[0]] if axes else 'construction')
        rev['findings'].append(dict(module=m['id'],target=target,metric=metric,band='whole',
                    severity='major',remedy='shape',evidence=item['evidence'],fix=item['structure'] or item['category']))

def brief(m):
    if not m.get('interpretations'):return ''
    return ('\nRevised readings override earlier guesses, including misleading IDs. Keep IDs for physics. '
            'Build the actual construction and distinctive visible cues. Revised local dimensions in metres '
            'supersede the prior. Refit connected geometry, contacts and support. '
            +encode(m['interpretations']))
