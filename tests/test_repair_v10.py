import pytest
from types import SimpleNamespace
from pathlib import Path
from forma import constraints as c
from forma import editable_parameters as ed
from forma.repair_router import RepairRouter
from forma import parameter_repair as param
from forma import repair_evaluator as evaluator
from forma.constraint_solver import separate,align
from forma.common import Job,dump

def test_levels():
    rows=[dict(metric='position',remedy='placement')]
    assert c.classify(rows,0,True)==1
    assert c.classify(rows,1,True)==2
    assert c.classify(rows,2,True)==3
    for row in [dict(metric='construction'),dict(_source='missing'),dict(replan=True),dict(severity='critical')]:
        assert c.classify(rows+[row],0,True)==3

program="""# oak – café
m=mat('oak','#414141','wood',.37,.05,.2)
a=body('item',(-.1,.1,0),mass=1.2)
q=hinge(a,'door',(.2,-.1,.5),'Z',(-90,0),mass=1,damping=.5)
box(a,(0,0,.5),(.3,.5,.9),m)
"""
def test_literals():
    reg=ed.slots(program)
    assert all('mass'not in p['field'] and 'limit'not in p['field'] for p in reg.values())
    ident=next(q['id'] for q in reg.values() if q['field'].endswith('roughness'))
    changed=ed.apply(program,reg,[dict(id=ident,value=.54)])
    assert changed==program.replace('.37','0.54')
    for value in [1.1,0.,False,float('nan'),'.1','shell()',.37]:
        with pytest.raises(ValueError):ed.apply(program,reg,[dict(id=ident,value=value)])
    with pytest.raises(ValueError):ed.apply(program,reg,[dict(id=ident,value=.54)]*2)
    with pytest.raises(ValueError):ed.apply(program.replace('.37','.47'),reg,[dict(id=ident,value=.54)])
    with pytest.raises(ValueError):ed.apply(program,{},[dict(id=ident,value=.44)])

def test_projection_solver(monkeypatch):
    from forma import constraint_solver as s
    import numpy as np
    monkeypatch.setattr(s,'points',lambda *args:np.array([[0,0,0],[.25,.3,.25]]))
    monkeypatch.setattr(s,'project',lambda c,p,wh:(p[:,:2]*1000,np.ones(len(p))))
    m=dict(id='obj',mode='fixed',wall='free',box=[155,0,405,300],yaw_deg=0)
    plan=dict(camera={},modules=[m],aspect=1)
    old=dict(moves=[],change_camera=False)
    out,effects=align(old,plan,{},dict(obj=[dict(metric='position')]))
    assert not old['moves'] and out['moves'][0]['dx']==pytest.approx(.155,abs=.006)
    assert effects[0]['estimated']<effects[0]['before']
    m['binding']='opening'
    assert not align(old,plan,{},dict(obj=[dict(metric='position')]))[0]['moves']

def test_pair_separation():
    owner=dict(id='mod',yaw_deg=0,primary=[])
    sc=dict(bodies=[dict(id='mod_frame',mass=0,module='mod'),dict(id='mod_item',mass=1,module='mod')])
    issues=[dict(kind='OBB',a='mod_frame',b='mod_item',direction_move_b=[1,0,0],depth_m=.004)]
    new,proof=separate(program,issues,owner,sc)
    assert proof['body']=='mod_item' and '-0.0945'in new
    issues[0]['trial']='gravity'
    assert separate(program,issues,owner,sc)==(None,None)

def test_numeric_proposal(tmp_path):
    m=dict(id='mod',size=[1.,1.,1.])
    stub=SimpleNamespace(job=Job(tmp_path),module=lambda k:m)
    def ask(label,prompt,pics,schema,**kwargs):
        assert 'assembly_span_x' in prompt and 'hinge(' not in prompt
        return dict(reason='scale',edits=[dict(id='assembly_span_x',value=1.1)])
    stub.brain=SimpleNamespace(ask=ask)
    assert param.propose(stub,'mod',program,[dict(metric='span_x')])==program
    assert m['size'][0]==1.1
    stub.brain.ask=lambda *a,**kw:dict(reason='bad',edits=[dict(id='assembly_span_x',value=3.)])
    with pytest.raises(ValueError):param.propose(stub,'mod',program,[dict(metric='span_x')])
    assert m['size'][0]==1.1

def test_history_and_rollback(tmp_path):
    row=dict(module='m',metric='position',remedy='placement',target='primary')
    def rev(name,x,passed):
        root=tmp_path/name
        dump(root/'projection_check.json',dict(m=dict(primary=dict(actual=[x,10,600,800],goal=[20,10,600,800]))))
        reports=dict(final=dict(passed=False,findings=[row]),geometry=dict(passed=passed))
        return SimpleNamespace(root=root,reports=reports,state=dict(versions=dict(m=1)))
    a,b,d=rev('a',70,True),rev('b',20,False),rev('d',25,True)
    w=SimpleNamespace(job=Job(tmp_path),modules={'m':{}})
    r=RepairRouter(w)
    r.open(a,'final',1);r.visual({'m':[row]},{'m'},set(),{},0);r.submitted()
    assert r.routes['m']['level']==1 and not r.close(b,True)
    r.open(a,'final',2);r.visual({'m':[row]},{'m'},set(),{},0);r.submitted()
    assert r.routes['m']['level']==2 and r.close(d,True)
    assert not r.stalls('m',[row])
