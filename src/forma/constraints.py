"""Typed observations attached to a plan. These are not acceptance thresholds."""
from collections import defaultdict
from .dependency_graph import digest

def catalog(plan,graph):
    modules={}
    for m in plan['modules']:
        modules[m['id']]={k:m[k] for k in ('box','details','primary','wall','ground','binding','anchors',
                                             'loose','installed','structures','actions','interiors','size') if k in m}
    return dict(schema=1,units=dict(distance='m',image='0..1000',angle='degree'),
                hard=['enclosure','inventory','supports','collision','joint_tree','travel','motion','operation'],
                soft=['framing','silhouette','material','light','change_from_parent'],
                topology=graph.get('edges',[]),modules=modules,
                evidence='Use original observations and existing behavior contracts. Unknown interiors remain hypotheses.')

def key(k,row):
    return digest([k,row.get('target','primary'),row.get('metric') or row.get('remedy'),
                   row.get('band','whole'),row.get('field','')])[:20]

def groups(report):
    out=defaultdict(list)
    for name in ('findings','structural_failures','replans','missing'):
        for row in report.get(name,[]) or []:
            if isinstance(row,dict) and row.get('module'):
                out[row['module']].append(dict(row,_source=name))
    for row in report.get('moves',[]):
        if row.get('id') and row['id'] not in out:
            out[row['id']].append(dict(target='primary',metric='position',remedy='placement',_source='moves'))
    return dict(out)

def structural(row):
    return (row.get('_source') in ('structural_failures','missing','replans')
            or row.get('joint') or row.get('replan') or row.get('severity')=='critical'
            or row.get('metric') in ('construction','profile','detail','missing')
            or row.get('remedy') in ('opened','missing','structure'))

def classify(rows,stalls,solved=False):
    if not rows or any(structural(r) for r in rows):return 3
    if stalls>=2:return 3
    if solved and not stalls:return 1
    metrics={'span_x','span_y','span_z','finish','lighting','position','pose','hinge','joint','clearance'}
    if all(r.get('metric')in metrics or r.get('remedy')in ('placement','lighting','finish') for r in rows):
        return 2 if stalls<2 else 3
    return 3

def collision_id(row):
    pair=sorted(str(row.get(k,'')) for k in ('a','b'))
    return digest([row.get('kind',''),pair,row.get('joint',''),row.get('id','')])[:16]

def physical(report,graph,modules):
    owners=graph.get('owners',{});out=defaultdict(list)
    for issue in report.get('issues',[]):
        if not isinstance(issue,dict):continue
        nodes=set()
        for field in ('a','b','body','joint','id','module','module_a','module_b'):
            node=issue.get(field)
            if not isinstance(node,str):continue
            k=owners.get(node,node)
            if k in modules:nodes.add(k)
        for k in sorted(nodes):
            out[k].append(dict(metric='clearance',target=collision_id(issue),kind=issue.get('kind'),depth=issue.get('depth_m')))
    for k in report.get('inventory',{}):
        if k in modules:out[k].append(dict(metric='construction',target='inventory',severity='critical'))
    return dict(out)
