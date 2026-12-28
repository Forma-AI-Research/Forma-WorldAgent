"""Render an Isaac trace in a fresh in-memory Blender copy. Never writes a blend layer."""
from pathlib import Path
import sys,os,math,hashlib
import numpy as np
import bpy
from mathutils import Vector,Matrix,Quaternion
from forma.common import read,dump,require,sha
from forma.blender import cam_pose,cuda
from forma.optics import orbit,corners,basis
def place(rows,objs):
    for x,o in zip(rows,objs):
        o.location=x[:3];o.rotation_quaternion=[x[6],x[3],x[4],x[5]]
def lens_for(scene,sc,b,k,ids,trace,objs,look,ordinal):
    i=ids.index(k);cloud=[]
    for row in trace[::max(1,len(trace)//35)]:
        x=row[i];A=np.asarray(Quaternion((x[6],*x[3:6])).to_matrix())
        for shape in b['shapes']:
            v=np.array(shape['s'])/2
            cloud.append((corners(-v,v)@np.asarray(shape['R']).T+shape['c'])@A.T+x[:3])
    cloud=np.vstack(cloud);a=cloud.min(0);z=cloud.max(0);center=(a+z)*.5
    base=np.array(look['p'])-center
    local=np.array(b['R'])
    guesses=[base,local@np.array([-.48,-1,.33]),local@np.array([.45,-1,.53]),local@np.array([.02,-1,.23])]
    for angle in [0,45,-45,90,-90,135,-135,180]:
        f=math.radians(angle);guesses.append(np.array([math.sin(f),-math.cos(f),.42]))
    W,D,H=sc['room'];best=-1e12;cam=look
    dg=bpy.context.evaluated_depsgraph_get()
    for ix,delta in enumerate(guesses):
        u=delta/max(1e-9,np.linalg.norm(delta))
        u[2]=np.clip(u[2],-.45,.85);u=u/max(.001,np.linalg.norm(u))
        for fov in (52,73):
            B=basis(orbit(center,u,fov));org=(cloud-center)@B
            edge=np.maximum(abs(org[:,0]),abs(org[:,1])*16/9)
            length=max(.35,float(np.max(org[:,2]+edge*1.24/math.tan(math.radians(fov/2)))))
            eye=center+u*length
            if min(eye)<=.015 or np.any(eye>=np.array([W,D,H])-.01):continue
            hits=0;miss=0
            for target in [center,*[np.array(p) for p in corners(a,z)*.37+center*.63]]:
                direction=Vector(target-eye)
                hit,p,n,f,o,m=scene.ray_cast(dg,Vector(eye),direction.normalized(),distance=direction.length+.03)
                if hit and o and o.parent and o.parent.name==k:hits+=1
                elif hit and (Vector(eye)-p).length<direction.length*.70:miss+=1
            score=hits*2.7-miss*3.9+(.7 if ix==0 else .15)+np.dot(u,local@[0,-1,.28])*.28-fov*.004
            if score>best:cam=orbit(center,u*length,fov);best=score
    return cam
def main(root,obs,target,pilot):
    sc=read(root/'scene.json')
    bpy.ops.wm.open_mainfile(filepath=str(root/'scene.blend'),load_ui=False,use_scripts=False)
    scene=bpy.context.scene
    cuda(scene)
    rank=int(os.environ.get('FORMA_RANK',0))
    width=int(os.environ.get('FORMA_WIDTH',1))
    require(0<=rank<width,'invalid CUDA rank')
    unique=0
    scene.render.threads_mode='FIXED';scene.render.threads=int(os.environ.get('FORMA_THREADS',28))
    scene.render.resolution_percentage=100
    scene.render.resolution_x=960;scene.render.resolution_y=540
    scene.cycles.samples=6;scene.cycles.max_bounces=5;scene.cycles.diffuse_bounces=3
    scene.cycles.use_adaptive_sampling=False;scene.cycles.use_denoising=True;scene.cycles.seed=239
    scene.render.use_persistent_data=True;scene.render.image_settings.file_format='PNG'
    scene.render.image_settings.compression=10
    cam=scene.camera
    with np.load(obs/'demo.npz',allow_pickle=False) as z:
        ids=z['names'].tolist();trace=z['pose'];require(str(z['sha256'])==sha(root/'scene.usd'),'trace version')
    objs=[bpy.data.objects[k] for k in ids]
    for ob in objs:
        ob.constraints.clear();ob.parent=None;ob.rotation_mode='QUATERNION'
    bodies={b['id']:b for b in sc['bodies']}
    cuts=read(obs/'shots.json');rows=[];total=0
    target.mkdir(exist_ok=True,parents=True)
    for i,shot in enumerate(cuts):
        k=shot['id'];a=shot['start'];n=shot['frames']
        place(trace[a],objs);bpy.context.view_layer.update()
        c=lens_for(scene,sc,bodies[k],k,ids,trace[a:a+n],objs,sc['camera'],i)
        cam_pose(cam,c)
        memo={};files=[]
        for j in (sorted(set([0,n//5,n//2,n-1])) if pilot else range(n)):
            pose=trace[a+j];cache=hashlib.sha256(pose.tobytes()).hexdigest()
            if cache in memo:filename=memo[cache]
            else:
                place(pose,objs);bpy.context.view_layer.update()
                filename='shot%02d_%03d.png'%(i,j)
                p=target/filename
                responsible=(unique%width)==rank
                unique+=1
                if responsible and not p.exists():
                    scene.render.filepath=str(p)
                    bpy.ops.render.render(write_still=True)
                memo[cache]=filename
            files.append(filename);total+=1
            if total%30==0:print('FRAME',total,flush=True)
        rows.append(dict(id=k,camera=c,images=files,distinct=len(memo),action=shot['action']))
        dump(target/('clips.json' if not rank else 'rank_%d.json'%rank),rows)
    print('FILM_OK',total,flush=True)
if __name__=='__main__':main(*[Path(s).resolve() for s in sys.argv[1:4]],'--pilot' in sys.argv)
