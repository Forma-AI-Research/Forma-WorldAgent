"""End-to-end independent sag fixture. Includes negative control and interaction checks."""
from pathlib import Path
from forma.common import Job,require,read,dump,sha
from forma.usd import export
from forma.audit import check
from forma.stability import attribution,propose,apply
from forma.dynamics import test
from forma.contacts import inspect
from bench import bench
import sys,shutil

def main(root):
    require(not root.exists(),'fixture needs a clean directory')
    bench(root,'mesh',True,True,True)
    job=Job(root);src=root/'case'
    sc=read(src/'scene.json')
    require(any('soft_detail_coverage' in b for b in sc['bodies']),'uncovered fabric detail')
    stage=inspect(sc,src,181)
    require(stage['passed'],'fixture intersects '+str((stage['initial']+stage['travel'])[:1]))
    export(src)
    check(src)
    folder,v=test(job,src,sc,'pilot')
    require(v['issues'] and all(x['kind']=='REST' for x in v['issues']),'expected a reproducible failed rest measurement')
    attribution_log=attribution(sc,folder/'gravity.npz',v['issues'])
    proposed=propose(sc,attribution_log)
    dump(root/'attribution.json',attribution_log)
    dump(root/'targets.json',proposed)
    require(proposed,'could not detect source of drift')
    dest=root/'adjusted';dest.mkdir()
    for p in ('meshes.json','meshes.npz','textures.json'):shutil.copyfile(src/p,dest/p)
    shutil.copytree(src/'textures',dest/'textures')
    apply(dict(spring_neutrals=proposed),sc)
    dump(dest/'scene.json',sc)
    export(dest)
    check(dest)
    require(sha(src/'scene.usd')!=sha(dest/'scene.usd'),'unchanged USD')
    require(sha(src/'meshes.npz')==sha(dest/'meshes.npz'),'modified geometry')
    _,after=test(job,dest,sc,'full')
    require(after['passed'],str(after['issues'][:2]))
    job.event('fixture.passed',before=v['checks']['gravity']['peak_mm'],after=after['checks']['gravity']['peak_mm'],
              choices=proposed,native=after['checks']['native'])
if __name__=='__main__':main(Path(sys.argv[1]).resolve())
