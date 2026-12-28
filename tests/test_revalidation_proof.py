"""Tampering and provenance checks for offline verification."""
import importlib,json,zipfile
from pathlib import Path
import pytest

@pytest.fixture
def verifier(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1]/'tools'))
    return importlib.import_module('verify_revalidation')

def test_runtime_identity_and_membership(tmp_path,verifier):
    usd=tmp_path/'scene.usd';usd.write_bytes(b'valid-candidate')
    digest=verifier.sha(usd)
    (tmp_path/'runtime_manifest.json').write_text(json.dumps({'scene.usd':digest}))
    runtime=tmp_path/'scene_runtime.zip'
    with zipfile.ZipFile(runtime,'w') as z:z.write(usd,'scene.usd')
    proof={'runtime_sha256':verifier.sha(runtime)}
    assert verifier.runtime(tmp_path,digest,proof)=={'scene.usd':digest}
    usd.write_bytes(b'substitute')
    with pytest.raises(ValueError,match='USD digest'):verifier.runtime(tmp_path,digest,proof)
    usd.write_bytes(b'valid-candidate')
    with zipfile.ZipFile(runtime,'a') as z:z.writestr('untracked','extra')
    proof['runtime_sha256']=verifier.sha(runtime)
    with pytest.raises(ValueError,match='membership'):verifier.runtime(tmp_path,digest,proof)
    with pytest.raises(ValueError,match='member'):verifier.local(tmp_path,'../out.json')

def test_flags_cannot_inherit_visual_verdict(tmp_path,verifier):
    (tmp_path/'code.json').write_text('{}')
    code=verifier.sha(tmp_path/'code.json')
    a=dict(seq=1,parent_hash='',event='revalidation.start',code=code,original='A',parent='B',revision='r012',model_requests=0)
    b=dict(seq=2,parent_hash=verifier.digest(a),event='revalidation.end',version='C',requested_checks={'usd':True},model_requests=0)
    def write(rows):
        (tmp_path/'events.jsonl').write_text(''.join(json.dumps(dict(r,event_hash=verifier.digest(r)))+'\n' for r in rows))
    write([a,b])
    proof=dict(events=dict(length=2,digest=verifier.digest(b)),code_sha256=code,original_sha256='B',source='A',
               source_revision='r012',output_sha256='C',checks={'usd':True},model_requests=0,review='NOT_RERUN')
    assert verifier.chain(tmp_path,proof)==[a,b]
    with pytest.raises(ValueError,match='attribution'):verifier.chain(tmp_path,dict(proof,review='PASS'))
    write([a,dict(b,event='api.start')])
    with pytest.raises(ValueError,match='model request'):verifier.chain(tmp_path,proof)
    write([a,dict(b,parent_hash='')])
    with pytest.raises(ValueError,match='broken event'):verifier.chain(tmp_path,proof)
