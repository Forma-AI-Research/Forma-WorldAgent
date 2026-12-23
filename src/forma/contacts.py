"""Independent box, rendered triangle and actual simulated pose checks."""
from pathlib import Path
from collections import defaultdict
import numpy as np
import ctypes,math,time,itertools,sys
from scipy.spatial.transform import Rotation
import fcl
from .common import BASE,HERE,dump,read,require,sha,encode
from .assembly import by_id,summary

TOL=1e-6
def vec(a):return np.asarray(a,dtype=np.float64)
def setup():
    shared=BASE/'.runtime/sat.so'
    require(shared.is_file(),'compile src/forma/sat.cpp first')
    sat=ctypes.CDLL(str(shared)).overlaps
    real=np.ctypeslib.ndpointer(dtype=np.float64,flags=('C_CONTIGUOUS','ALIGNED'))
    integer=np.ctypeslib.ndpointer(dtype=np.int32,flags=('C_CONTIGUOUS','ALIGNED'))
    sat.argtypes=[ctypes.c_int,real,real,integer,ctypes.c_double,ctypes.c_int,real]
    sat.restype=ctypes.c_int
    return sat
class Boxes:
    def __init__(self,sc):
        self.sc=sc;self.items=by_id(sc);self.names=list(self.items)
        self.ix={k:i for i,k in enumerate(self.names)}
        self.poses=np.array([[*b['p'],*vec(b['R']).ravel()] for b in self.items.values()],float)
        self.dynamic=np.array([(i+1 if b['mass'] else -1) for i,b in enumerate(self.items.values())],np.int32)
        self.shapes=np.array([[i,j,*s['c'],*vec(s['R']).ravel(),*s['s']] for i,b in enumerate(self.items.values()) for j,s in enumerate(b['shapes'])],float).reshape(-1,17)
        self.wheels=[i for i,b in enumerate(self.items.values()) if any(s.get('type')=='wheel' for s in b['shapes'])]
        self.sat=setup();self.out=np.zeros((8192,8),float)
        self.direct=defaultdict(list)
        for b in self.items.values():
            if b['joint']:self.direct[b['joint']['parent']].append(b['id'])
    def tree(self,k):return [k]+[leaf for child in self.direct[k] for leaf in self.tree(child)]
    def raw(self,P=None,masks=None):
        P=self.poses if P is None else P
        if self.wheels:
            P=P.copy()
            # A spinning circular tire is invariant to roll. Align one transverse
            # box axis to the ground normal projected onto its cross section.
            A=P[self.wheels,3:].reshape(-1,3,3)[:,:,0]
            B=np.cross([0,0,1],A)
            B=B/np.maximum(np.linalg.norm(B,axis=1,keepdims=True),1e-10)
            ok=np.linalg.norm(B,axis=1)>.9
            P[np.array(self.wheels)[ok],3:]=np.stack((A,B,np.cross(A,B)),2)[ok].reshape(-1,9)
        n=self.sat(len(self.shapes),self.shapes,P,self.dynamic if masks is None else masks,TOL,len(self.out),self.out)
        require(n<len(self.out),'overlap diagnostics overflow')
        return self.out[:n].copy()
    def report(self,rows):
        details={}
        for a,b,i,j,d,x,y,z in rows:
            k,l=self.names[int(a)],self.names[int(b)]
            if (k,l) in details and details[k,l]['depth_m']>=d:continue
            details[k,l]=dict(kind='OBB',a=k,b=l,i=int(i),j=int(j),depth_m=round(float(d),8),
                              direction_move_b=np.round([x,y,z],5).tolist())
        return list(details.values())
    def setpose(self,P,k,value):
        j=self.items[k]['joint'];par=self.ix[j['parent']]
        pivot=P[par,:3]+P[par,3:].reshape(3,3)@j['pivot']
        axis=P[par,3:].reshape(3,3)@j['axis']
        idx=[self.ix[l] for l in self.tree(k)]
        if j['type']=='slide':P[idx,:3]+=axis*value
        else:
            delta=Rotation.from_rotvec(axis*math.radians(value)).as_matrix()
            P[idx,:3]=(P[idx,:3]-pivot)@delta.T+pivot
            P[idx,3:]=(delta@P[idx,3:].reshape(-1,3,3)).reshape(-1,9)
    def scans(self,count):
        for b in self.items.values():
            k=b['id'];j=b['joint']
            if not j or j.get('test','stroke')!='stroke':continue
            init=self.poses.copy()
            for req in j.get('requires',[]):
                hinge=self.items[req]['joint']
                self.setpose(init,req,max([hinge['low'],hinge['high']],key=abs))
            mask=np.zeros_like(self.dynamic)
            for n in self.tree(k):mask[self.ix[n]]=1
            for pos in np.linspace(j['low'],j['high'],count):
                P=init.copy();self.setpose(P,k,pos)
                yield k,float(pos),P,mask

class Surfaces:
    def __init__(self,boxes,root,usd=None):
        self.boxes=boxes;self.objects=[];self.center=[];self.half=[];self.ranges=[]
        parts=defaultdict(list)
        for m in read(root/'meshes.json'):parts[m['body']].append(m)
        with np.load(root/'meshes.npz',allow_pickle=False) as z:
            for name in boxes.names:
                vs=[];fs=[];ranges=[];ntri=nv=0
                for m in parts[name]:
                    k=m['key']
                    if usd:
                        from pxr import UsdGeom
                        mesh=UsdGeom.Mesh.Get(usd,'/World/Objects/'+name+'/Visual/'+k)
                        v=np.array(mesh.GetPointsAttr().Get(),float);f=np.array(mesh.GetFaceVertexIndicesAttr().Get()).reshape(-1,3)
                    else:v=z[k+'v'];f=z[k+'f']
                    fs.append(f+nv);nv+=len(v);vs.append(v)
                    ntri+=len(f);ranges.append((ntri,m['mat']))
                require(vs,'missing meshes on '+name)
                v=np.vstack(vs).astype(float);f=np.vstack(fs).astype(np.int32)
                lo=v.min(0);hi=v.max(0)
                self.center.append((hi+lo)*.5);self.half.append((hi-lo)*.5)
                model=fcl.BVHModel();model.beginModel(len(f),len(v));model.addSubModel(v,f);model.endModel()
                self.objects.append(fcl.CollisionObject(model))
                self.ranges.append(ranges)
        self.center=np.array(self.center);self.half=np.array(self.half)
        self.req=fcl.CollisionRequest(num_max_contacts=1,enable_contact=True)
        # Meshes are immutable for the lifetime of this index. Only the
        # most recent identical pair of full-precision poses is reusable.
        self.last_pairs={}
        self.exact_hits=0;self.exact_queries=0
    def pairs(self,P,mask):
        R=P[:,3:].reshape(-1,3,3)
        center=P[:,:3]+np.einsum('ijk,ik->ij',R,self.center)
        half=np.einsum('ijk,ik->ij',abs(R),self.half)
        lo,hi=center-half,center+half
        active=np.where(mask>0)[0]
        eligible=(mask[active,None]!=mask[None,:]) & ((mask[None,:]<=0)|(active[:,None]<np.arange(len(P))))
        for k in range(3):
            eligible &= (hi[active,k,None]>=lo[None,:,k]) & (lo[active,k,None]<=hi[None,:,k])
        i,j=np.where(eligible);i=active[i]
        contacts=[];updated=set()
        keys={q:P[q].tobytes() for q in set(i)|set(j)}
        for a,b in zip(i,j):
            prev=self.last_pairs.get((a,b));self.exact_queries+=1
            if prev is not None and prev[0]==keys[a] and prev[1]==keys[b]:
                self.exact_hits+=1
                if prev[2] is not None:contacts.append(dict(prev[2],point=list(prev[2]['point'])))
                continue
            for q in (a,b):
                if q in updated:continue
                self.objects[q].setTransform(fcl.Transform(R[q].copy(),P[q,:3].copy()))
                updated.add(q)
            res=fcl.CollisionResult()
            record=None
            if fcl.collide(self.objects[a],self.objects[b],self.req,res)>0:
                hit=res.contacts[0]
                def material(i,j):return next((m for n,m in self.ranges[i] if n>j),'?')
                record=dict(kind='MESH',a=self.boxes.names[a],b=self.boxes.names[b],point=np.round(hit.pos,6).tolist(),
                              surface_a=material(a,hit.b1),surface_b=material(b,hit.b2))
                contacts.append(dict(record,point=list(record['point'])))
            self.last_pairs[a,b]=keys[a],keys[b],record
        return contacts

def inspect(sc,root=None,count=181,usd=None):
    st=time.perf_counter()
    boxes=Boxes(sc)
    surface=Surfaces(boxes,root,usd) if root else None
    def check(P,mask):
        conflicts=boxes.report(boxes.raw(P,mask))
        if surface:conflicts+=surface.pairs(P,mask)
        return conflicts
    initial=check(boxes.poses,boxes.dynamic)
    scans={};records={}
    if count>0:
        for k,v,P,mask in boxes.scans(count):
            scans[k]=scans.get(k,0)+1
            issues=check(P,mask)
            for issue in issues:
                key=(k,issue['kind'],issue['a'],issue['b'])
                if key not in records:
                    records[key]=dict(**issue,joint=k,first=round(v,6),sample_count=0,
                                      unit='deg' if boxes.items[k]['joint']['type']=='hinge' else 'm')
                record=records[key]
                record['last']=round(v,6);record['sample_count']+=1
                if issue.get('depth_m',0)>record.get('depth_m',0):
                    record.update(issue);record['deepest_at']=round(v,6)
    return dict(scope='dynamic vs all other bodies incl direct links; static/static and shapes within one rigid body excluded',
                mesh='USD' if usd else ('evaluated Blender' if root else None),obb_tol_m=TOL,initial=initial,
                scans=scans,travel=list(records.values()),tested_samples=sum(scans.values()),passed=not(initial or records),
                elapsed_s=round(time.perf_counter()-st,3))
def replay(boxes,surface,folder,name,steps,digest):
    start=time.perf_counter()
    with np.load(folder/(name+'.npz'),allow_pickle=False) as z:
        data=z['pose'];keys=z['names'].tolist()
        require(str(z['sha256'])==digest and int(z['hz'])==120,'wrong trajectory version')
        expect=[k for k,b in boxes.items.items() if b['mass']>0]
        require(keys==expect and data.shape==(steps,len(keys),7) and np.isfinite(data).all(),'incomplete pose coverage')
    idx=[boxes.ix[k] for k in keys];unique={};seen=[];conflicts={};P=boxes.poses.copy()
    r0=P[idx,3:].reshape(-1,3,3).copy()
    ids=np.empty(steps,np.int32)
    peak_mm=peak_deg=0.
    for i,state in enumerate(data):
        buf=state.tobytes()
        if buf not in unique:
            unique[buf]=len(unique)
            P[idx,:3]=state[:,:3]
            R=Rotation.from_quat(state[:,3:]).as_matrix()
            P[idx,3:]=R.reshape(-1,9)
            peak_mm=max(peak_mm,float(np.linalg.norm(P[idx,:3]-boxes.poses[idx,:3],axis=1).max())*1000)
            trace=np.einsum('ijk,ijk->i',R,r0)
            peak_deg=max(peak_deg,float(np.degrees(np.arccos(np.clip((trace-1)/2,-1,1))).max()))
            issues=boxes.report(boxes.raw(P))+surface.pairs(P,boxes.dynamic)
            for x in issues:
                key=(x['kind'],x['a'],x['b'])
                if key not in conflicts:conflicts[key]=dict(**x,first_step=i+1,unique_states=0)
                pair=conflicts[key];pair['unique_states']+=1
                if pair.get('depth_m',0)<x.get('depth_m',0):pair.update(x);pair['deepest_step']=i+1
        ids[i]=unique[buf]
    response=dict(name=name,trace_sha256=sha(folder/(name+'.npz')),usd_sha256=digest,steps=steps,
                  hz=30 if name=='demo' else 120,covered=len(ids),unique_states=len(unique),pose_index=ids.tolist(),
                  bodies=len(idx),peak_mm=peak_mm,peak_deg=peak_deg,collisions=list(conflicts.values()),
                  passed=not conflicts,elapsed_s=round(time.perf_counter()-start,3))
    return response
if __name__=='__main__':
    root=Path(sys.argv[1]);sc=read(root/'scene.json')
    check=inspect(sc,root)
    dump(root/'geometry.json',check)
    print('initial',len(check['initial']),'travel',len(check['travel']),check['tested_samples'],check['elapsed_s'])
    print(check['travel'][:2])
    if len(sys.argv)>2:
        box=Boxes(sc);meshes=Surfaces(box,root)
        report=replay(box,meshes,Path(sys.argv[2]),'gravity',1200,sha(root/'scene.usd'))
        dump(root/'rest.json',report);print('motion',report['passed'],report['unique_states'],report['collisions'][:2])
