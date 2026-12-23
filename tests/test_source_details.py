from copy import deepcopy
import numpy as np
import pytest
from PIL import Image
from forma import source_details as details
from forma.common import read,sha
from forma.local_details import review_views

def checker(folder):
    y,x=np.mgrid[:620,:800]
    src=folder/'source.png'
    Image.fromarray(((x//5+y//5)%2*151+31).astype(np.uint8)).convert('RGB').save(src)
    return src

def test_inventory_and_owner_crops(tmp_path):
    src=checker(tmp_path);before=sha(src)
    modules=[dict(id='part'+str(i),box=[0,0,560,780],
                  details={str(a):[a,55,a+84,148] for a in (24,116,208,300)}) for i in range(8)]
    prior=deepcopy(modules)
    folder=tmp_path/'closeups'
    guide=details.prepare(src,modules,folder,inventory=True)
    assert len(guide)==1 and guide[0][2]<=600
    info=read(guide[0][1].with_suffix('.json'))
    assert len(info['rows'])==len({r['owner'] for r in info['rows']})==6
    assert len(details.prepare(src,modules,folder))==8
    for m in modules:
        pairs=details.owner_images(folder,m['id'])
        assert len(pairs)==1
        path=pairs[0][1]
        assert path.stem==m['id'] and len(read(path.with_suffix('.json'))['rows'])==3
        assert Image.open(path).size==(288,588)
    assert not details.owner_images(folder,'other')
    assert modules==prior and sha(src)==before
    path.write_bytes(b'bad')
    with pytest.raises(ValueError,match='changed'):details.owner_images(folder,m['id'])

def test_featureless_and_tiny_evidence_skipped(tmp_path):
    assert not details.prepare(None,[{'id':'empty'}],tmp_path)
    src=checker(tmp_path)
    m=dict(id='alpha',box=[0,0,220,250],details={'tiny':[0,0,21,10],'large':[2,5,180,187]})
    assert not details.prepare(src,[m],tmp_path)
    Image.new('RGB',(500,500),'gray').save(src)
    m['details']['flat']=[1,1,96,64]
    assert details.prepare(src,[m],tmp_path,inventory=True)==[]

def test_equal_extents_can_still_warrant_review(tmp_path):
    src=checker(tmp_path)
    render=tmp_path/'reference.png'
    Image.new('RGB',(710,550),'gray').save(render)
    rect=[24,55,130,137]
    record=dict(target=rect,visible=rect,pixels=270)
    visible={str(i):{'piece':record,'alternate':record} for i in range(4)}
    visible['lost']={'piece':dict(record,visible=None,pixels=0)}
    previous=deepcopy(visible)
    output=[]
    result=review_views(tmp_path,src,visible,output)
    assert len(output)==1
    assert len(result)==len({r['owner'] for r in result})==3
    assert result[0]['owner']=='lost' and result[0]['seen'] is None
    assert result[1]['reason']=='inspect_surface_cues'
    assert visible==previous
    with Image.open(src) as im:
        assert not details.supplement(im,im,visible,[])
        assert not details.supplement(im,im,visible,result)

def test_diagnostic_evidence_includes_owner_crops_and_meter_only(tmp_path):
    from forma.publish import diagnostic_evidence
    src=tmp_path/'job'
    rev=src/'candidate'
    files=['analysis/closeups/owners/A.png','analysis/closeups/overview.json',
           'candidate/rtx_meter/sample.png','candidate/rtx_meter/trace.json']
    for f in files+['candidate/rtx_meter/scratch.bin','analysis/outside.png']:
        (src/f).parent.mkdir(parents=True,exist_ok=True)
        (src/f).write_bytes(b'content')
    proofs={}
    diagnostic_evidence(src,rev,proofs)
    assert proofs=={f.removeprefix('candidate/'):src/f for f in files}
