import numpy as np
from forma.dependency_graph import impact,changes
from forma.spatial import interpret,bind,wall_target
from forma.agents import Assembler

def test_invalidates_only_to_neighbour_boundary():
    graph=dict(nodes=list('abcde'),edges=[('a','b','support'),('b','c','joint'),
            ('c','d','sweep'),('d','e','adjacent'),('c','b','support')])
    assert list(impact(graph,{'a':3}).values())==['REBUILD','REASSEMBLE','REASSEMBLE','RECHECK','REUSE']

def test_shared_finish_and_light():
    g=dict(nodes=list('abc'),edges=[('material:oak','a','material'),('material:oak','b','material'),
           ('light:k','b','light'),('light:k','c','light')])
    assert impact(g,{'material:oak':2})==dict(a='RECHECK',b='RECHECK',c='REUSE')
    assert impact(g,{'light:k':2})==dict(a='REUSE',b='RECHECK',c='RECHECK')

def test_mount_and_group():
    m=dict(id='entry',wall='free',loose=['piece1'],installed=['rail'],wall_gap=.1,yaw_deg=-90.,
           size=[.9,.08,2.1],origin=[1.,2.,.2])
    plan=dict(modules=[{'id':'shell'},m],room=[4.,5.,3.],enclosure={})
    interpret(plan,dict(bindings=[dict(id='entry',kind='opening',side='back',host='',face='front')],
              series=[dict(id='entry',count=14,stem='piece',members=['piece1'],layout='two groups')]))
    bind(plan)
    assert len(set(m['loose']))==14 and m['yaw_deg']==0 and m['origin'][1]>4.9
    assert len(plan['enclosure']['apertures'])==1 and m['origin'][2]==0
    bind(plan)
    assert len(plan['enclosure']['apertures'])==1

def test_wall_score_uses_rest_extent_not_sweep():
    m=dict(id='m',wall='right',binding='mounted',wall_gap=.01,primary=['main'])
    args=[(np.array([3.,1.,0.]),np.array([.1,.1,.1]),np.eye(2),s,'m_main')for s in ('','turn')]
    args[-1][0][0]=3.5
    axis,d=wall_target(m,args,[4.,3.])
    assert axis==0 and abs(d-.89)<1e-7

def test_per_subject_memo():
    a=Assembler();a.cache_hits=[];a.misses=[]
    p={'modules':[dict(id=k,yaw_deg=0,origin=[0.,0.,0.])for k in ('shell','a','b')]}
    sc={'bodies':[dict(module=k,id=k,joint=None)for k in 'ab']}
    calls=[]
    def generate(s,p):
        k=s['bodies'][0]['module'];calls.append(k)
        return {k:[k]}
    for _ in range(2):a.envelopes(sc,p,generate)
    sc['bodies'][0]['p']=[1.,0.,0.]
    a.envelopes(sc,p,generate)
    assert calls==['a','b','a']

def test_changed_finish_does_not_trigger_rebuild():
    d=dict(subjects={'a':['v','p']},camera='c',room='r',environment='ev',finishes={},packing='')
    assert changes(d,dict(d,finishes={'oak':'f'}))=={'material:oak':2}
    assert changes(d,dict(d,subjects={'a':['v','p2']}))=={'a':2}

def test_assembly_replay_incremental(tmp_path):
    from types import SimpleNamespace
    from test_clearances import build_example
    from forma.common import Job,read
    from forma.agents import Scheduler,Reviewer
    from forma.contacts import inspect
    job=Job(tmp_path);job.freeze_actions=True;job.priorities={'brief':''};st=build_example(job)
    st.plan['v08']=True
    s=Scheduler.__new__(Scheduler)
    s.modeler=st;s.ctl=SimpleNamespace(work=st,scene=st.scene,job=job)
    s.assembler=Assembler();s.reviewer=Reviewer()
    from forma.dependency_graph import planned
    s.graph=planned(st.plan);s.parent=None;s.pending=None;s.base={}
    st.schedule=s
    original=s.run(tmp_path/'before')
    s.restore(SimpleNamespace(root=tmp_path/'before',v08_graph=s.graph,v08_snapshot=s.next_state[1]))
    st.plan['exposure']+=.08
    revised=s.run(tmp_path/'after')
    log=read(tmp_path/'after/incremental.json')
    assert len(log['envelope_hits'])==3 and not log['computed']
    assert original['bodies']==revised['bodies']
    assert inspect(revised,None,51)['passed']
    assert any(k=='joint'for a,b,k in s.graph['edges'])

def test_layout_ids():
    from forma.director import layout_contract
    import jsonschema
    import pytest
    ids=['one','two','three']
    z=layout_contract(ids)
    body=z['properties']['objects']
    assert body['items']['properties']['id']['enum']==ids
    assert body['minItems']==body['maxItems']==3
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate([],body)

def test_inventory_batches():
    from forma.planning import validate_counts
    from forma.interaction import validate
    import pytest
    names=['part'+str(i)for i in range(59)]
    m=dict(id='unit',loose=names,installed=[],actions=[])
    validate_counts(m,[59,0,0,0],True)
    assert list(map(len,m['inventory_batches']))==[55,4]
    bs=[dict(module='unit',id='unit_'+n,mass=1.,joint=None) for n in names]
    assert validate(m,bs)==0
    with pytest.raises(ValueError):validate(m,bs[:-1])
    with pytest.raises(ValueError):validate_counts(m,[59,56,0,0],True)
    with pytest.raises(ValueError):validate_counts(m,[59,0,0,0],False)
    with pytest.raises(ValueError):validate_counts(dict(m,loose=['x']*59),[59,0,0,0],True)

def test_new_camera_ignores_predecessor_calibration(tmp_path,monkeypatch):
    from test_clearances import build_example
    from forma.common import Job
    from forma import clearance,lighting
    from forma.agents import Assembler
    job=Job(tmp_path);job.freeze_actions=True;job.priorities={'brief':''}
    st=build_example(job)
    st.plan['v08']=True;st.plan['visibility_checked']=True
    st.assembler=Assembler()
    st.assembler.scope={};st.assembler.cache_hits=[];st.assembler.misses=[]
    st.assembler.pack_log=[]
    st.plan['photometry_fit']={'signature':'wrong'}
    observed=[]
    class StopAfterProbe(Exception):pass
    def probe(plan,sc):
        assert 'photometry_fit' in plan
        observed.append(sc)
        raise StopAfterProbe
    monkeypatch.setattr('forma.spatial.register',probe)
    import pytest
    with pytest.raises(StopAfterProbe):st.scene(tmp_path/'reg')
    assert observed
    with pytest.raises(ValueError,match='stale light calibration'):
        lighting.apply(observed[0],{'signature':'wrong'})
