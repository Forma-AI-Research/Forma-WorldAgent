"""Offline checks for the single-connection Windows / Linux delivery collector."""
from io import BytesIO
from pathlib import Path
import importlib.util,tarfile,pytest

spec=importlib.util.spec_from_file_location('collect',Path(__file__).resolve().parents[1]/'tools/collect.py')
collector=importlib.util.module_from_spec(spec)
spec.loader.exec_module(collector)

def archive(names,symlink=False):
    f=BytesIO()
    with tarfile.open(fileobj=f,mode='w') as t:
        dirinfo=tarfile.TarInfo('delivery/')
        dirinfo.type=tarfile.DIRTYPE;t.addfile(dirinfo)
        for n in names:
            data=b'test'
            info=tarfile.TarInfo(n)
            if symlink and n==names[-1]:
                info.type=tarfile.SYMTYPE;info.linkname='outside'
            else:info.size=len(data)
            t.addfile(info,BytesIO(data))
    f.seek(0);return f

def test_transfer(tmp_path):
    names=['result.json','delivery/SHA256.json','delivery/index.html']
    collector.unpack(archive(names),tmp_path)
    assert all((tmp_path/p).read_bytes()==b'test' for p in names)

@pytest.mark.parametrize('entry',['wrong','delivery/../../tmp','/root/file','delivery/foo/bar','delivery/../bad','delivery/.hidden','delivery/..','delivery/SHA256.json'])
def test_unsafe_transfer(tmp_path,entry):
    with pytest.raises(ValueError):collector.unpack(archive(['result.json','delivery/SHA256.json',entry]),tmp_path)

def test_missing_and_link(tmp_path):
    with pytest.raises(ValueError):collector.unpack(archive(['result.json','delivery/SHA256.json'],True),tmp_path)
    other=tmp_path/'second';other.mkdir()
    with pytest.raises(ValueError):collector.unpack(archive(['result.json']),other)

def test_disable_all_recovery_in_fresh_job(tmp_path):
    ss=importlib.util.spec_from_file_location('launcher',Path(__file__).resolve().parents[1]/'tools/start.py')
    mod=importlib.util.module_from_spec(ss);ss.loader.exec_module(mod)
    policy={'recover_programs_after_outage':True,'recover_exact_generation':True,'recover_source_after_budget':True,'visual_rounds':11}
    original=policy.copy()
    assert mod.policy_for_run(policy,False)==original
    out=mod.policy_for_run(policy,True)
    assert policy==original
    assert out['visual_rounds']==11
    assert all(out[k] is False for k in policy if k.startswith('recover_'))
