"""Loaded motion uses real forces, the same pose limits and measured geometry."""
import ast,copy,math
from pathlib import Path
import numpy as np
import pytest
from forma.dynamics import configure,protocol,supported_payload
from forma.field_review import TARGET

I=np.eye(3).tolist()
def solid(key='pad',mass=2.,x=0.,z=.05,support=None):
    s=[.45,.6,.1]
    return dict(id=key,root=key,module='module',p=[x,0.,z],R=I,joint=None,support=support,
        mass=mass,vis=[dict(t='soft' if key=='pad' else 'box',s=s,R=I)],
        shapes=[dict(c=[0.,0.,0.],R=I,s=s)])

def sample():
    return dict(actions_frozen=True,bodies=[
        solid(),solid('part',.4,-.19,.1504,'pad'),solid('cap',.2,-.19,.2508,'part'),
        solid('other',.8,.19,.1504,'pad')])

def test_stacked_payload_no_model_changes():
    scene=sample()
    before=copy.deepcopy(scene)
    cfg=configure(scene)
    assert [t['action'] for t in cfg['stress']]==['lift','release']
    for c in cfg['stress']:
        assert c['payload']==['cap','other','part']
        assert c['id']=='pad'
    assert scene==before

@pytest.mark.parametrize('patch',[
    dict(mass=0),dict(support='floor'),dict(joint={'type':'slide'}),
    dict(p=[1.,0.,.15]),dict(p=[0.,0.,.31]),dict(p=[.09,.04,.01])])
def test_exclude_unrelated_or_nonresting_links(patch):
    a=solid();b=solid('b',.3,0,.15,'pad');b.update(patch)
    assert not supported_payload({'pad':a,'b':b},'pad')

def test_cycle_and_symmetric_edges():
    a=solid();b=solid('part',.2,.2,.15,'pad')
    a['support']='part'
    b['shapes']*=2
    bodies={x['id']:x for x in (a,b)}
    assert supported_payload(bodies,'pad')==['part']

def worker_lift(offset):
    # Load the actual worker's pure calculation without importing the Kit runtime.
    src=Path(__file__).resolve().parents[1]/'workers/isaac.py'
    tree=ast.parse(src.read_text('utf8'))
    functions=[f for f in tree.body if isinstance(f,ast.FunctionDef) and f.name=='payload_lift']
    assert len(functions)==1
    env=dict(np=np,math=math,pose=lambda name:(np.array(offset),np.eye(3)))
    exec(compile(ast.Module(body=functions,type_ignores=[]),str(src),'exec'),env)
    return env['payload_lift']

def test_ramped_support_only_at_load_and_only_when_resting():
    group=[('test',1.5,np.zeros(3),np.array([0.,0.,1.]))]
    def forces(pos):
        f=worker_lift(pos)
        return [f('support',group,i,np.zeros(3),np.eye(3)) for i in range(76)]
    full=forces([0.,0.,1.])
    values=[r[0] for r in full]
    assert values[:13]==[0.]*13 and values==sorted(values)
    assert max(values)==pytest.approx(1.5*9.81)
    assert np.allclose(full[-1][1],[0.,0.,1.])
    assert max(r[0] for r in forces([0.,0.,1.31]))==0
    assert max(r[0] for r in forces([.3,0.,1.]))==0

def test_protocol_matches_action_contract_assessment_rules():
    sc=sample()
    rules=protocol(sc)
    assert rules['scope']==configure(sc)
    assert rules['visual']==dict(average_gte=86,min_gte=68,layout_structure_gte=75,
             no_major_or_critical=True,materials_lighting_gte=85,no_missing=True,fields_gte=TARGET)
    sc.pop('actions_frozen')
    assert protocol(sc)['visual']['average_gte']==78
