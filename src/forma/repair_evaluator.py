"""Separate diagnostic deltas from the official score and acceptance."""
import numpy as np
from .common import read
from .constraints import key,groups,collision_id


def measure(c,k,target='primary'):
    path=c.root/'projection_check.json'
    if not path.is_file():return None
    row=read(path).get(k,{}).get(target,{})
    if row.get('actual') and row.get('goal'):
        return round(float(np.mean(np.abs(np.subtract(row['actual'],row['goal'])))),3)

def count_errors(c,stage):
    return {k for k,r in c.reports.items() if isinstance(r,dict)and r.get('passed') is False and k!=stage}

def compare(parent,child,stage,routes,better):
    a=parent.reports[stage];b=child.reports.get(stage,{})
    now={key(k,r)for k,rows in groups(b).items()for r in rows}
    collisions={collision_id(row) for row in b.get('issues',[])if isinstance(row,dict)}
    regressions=sorted((count_errors(child,stage)-count_errors(parent,stage))&set(parent.reports))
    hard=[k for k in regressions if k in ('geometry','usd','pilot','full','migration')]
    meaningful=bool(b and not b.get('unavailable'))
    rows=[]
    for k,dec in routes.items():
        for row in dec['rows']:
            sig=key(k,row);target=row.get('target','primary')
            before=measure(parent,k,target);after=measure(child,k,target)
            changed=parent.state['versions'].get(k)!=child.state['versions'].get(k)
            if before is not None and after is not None:
                changed=changed or abs(before-after)>.1
            retained=sig in now
            if row.get('metric')=='clearance':
                retained=target in collisions
                fixed=not retained and (b.get('passed') or better)
            elif row.get('metric')=='position' and before is not None:
                fixed=after is not None and (before-after>max(.5,.08*before) or (after<3 and not retained))
            else:
                fixed=not retained and (b.get('passed') or better)
            improved=bool(meaningful and fixed and not regressions and (better or b.get('passed')))
            rows.append(dict(owner=k,level=dec['level'],issue=sig,deferred=dec.get('deferred',False),before=before,after=after,
                             changed=changed,recurs=retained,improved=improved))
    return dict(parent=parent.root.name,child=child.root.name,stage=stage,
                better=bool(better),regressions=regressions,reject=bool(hard),effects=rows)
