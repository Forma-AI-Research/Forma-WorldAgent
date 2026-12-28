"""Image-space diagnostics for arbitrary authored subjects. No object-type gates."""
import numpy as np
from .clearance import projection

def measure(plan,sc):
    rows=[]
    for m in plan['modules'][1:]:
        for name,rect in projection(sc,m,plan['camera'],plan['aspect']).items():
            actual=rect['actual']
            entry=dict(module=m['id'],part=name,**rect)
            if actual is not None:
                a=np.asarray(actual);b=np.asarray(rect['goal'])
                d=a-b
                entry.update(center_delta=((d[:2]+d[2:])*.5).round(2).tolist(),
                             size_delta=(d[2:]-d[:2]).round(2).tolist())
            rows.append(entry)
    return rows

def select_views(plan,previous):
    """Always consider a support with separate props and a prominent silhouette."""
    owners=plan['modules'][1:]
    ids={m['id'] for m in owners}
    pending=[f['module'] for f in (previous or {}).get('findings',[])
             if f['module'] in ids and f['severity']!='minor']
    def area(m):
        x,y,r,b=m['box']
        return (r-x)*(b-y)
    detail=sorted(owners,key=lambda m:(len(m.get('details',{})),len(m['loose']),m['box'][3]),reverse=True)
    prominent=sorted(owners,key=lambda m:(bool(m.get('shape_study')),m.get('profile')=='irregular',area(m)),reverse=True)
    return list(dict.fromkeys(pending[:1]+[m['id'] for pair in zip(detail,prominent) for m in pair]))[:2]
