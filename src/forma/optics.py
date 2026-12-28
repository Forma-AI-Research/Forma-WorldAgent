"""One pinhole convention for CV, Blender and OpenUSD. No learned dependencies."""
import math
import numpy as np
from itertools import product

def basis(c):
    yaw,tilt,roll=np.radians([c['yaw_deg'],c['down_deg'],c['roll_deg']])
    f=np.array([np.sin(yaw)*np.cos(tilt),np.cos(yaw)*np.cos(tilt),-np.sin(tilt)])
    x=np.array([np.cos(yaw),-np.sin(yaw),0])
    y=np.cross(x,f)
    return np.stack((x*np.cos(roll)+y*np.sin(roll),y*np.cos(roll)-x*np.sin(roll),-f),1)
def focal(c,w=36.0):return .5*w/np.tan(np.radians(c['hfov'])/2)
def project(c,p,wh):
    q=(np.asarray(p,float)-c['p'])@basis(c)
    z=-q[...,2:]
    return q[...,:2]*[1,-1]*(focal(c,wh[0])/np.maximum(z,.001))+np.asarray(wh)*.5, z[...,0]
def fit(observations,c,wh,efov=None):
    from scipy.optimize import least_squares
    w,h=wh;fields=('yaw_deg','down_deg','roll_deg','hfov')
    a=np.array([c[k] for k in fields],float)
    def opts(x):return {**c,**dict(zip(fields,x.tolist()))}
    def losses(x):
        camera=opts(x)
        axes=basis(camera);errors=[]
        for line in observations:
            v=axes['XYZ'.index(line['axis'])]
            p,q=np.array([line['start'],line['end']])*[w/1000,h/1000]
            length=np.linalg.norm(p-q)
            if length<w*.035:continue
            # homogeneous vanishing point; remains stable at infinity
            van=np.array([v[0]*focal(camera,w),-v[1]*focal(camera,w)])+v[2]*((p+q)/2-np.array(wh)/2)
            u=(q-p)/length
            error=math.degrees(math.asin(float(np.clip((u[0]*van[1]-u[1]*van[0])/max(.001,np.linalg.norm(van)),-1,1))))
            errors.append(error*min(1,length/(.20*w)))
        return np.array(errors)
    def cost(x):
        r=list(losses(x)/1.1)+list((x-a)/[7.,5.,2.,10.])
        if efov:r.append((x[3]-efov)/4.)
        return np.array(r)
    fit=least_squares(cost,a,loss='soft_l1',bounds=(np.maximum(a-[18.,16.,6.,19.],[-375,-60,-45,25]),
                      np.minimum(a+[18.,16.,6.,19.],[375,88,45,125])))
    return dict(initial=c,fitted=opts(fit.x),line_residual_deg_before=losses(a).round(3).tolist(),
                line_residual_deg_after=losses(fit.x).round(3).tolist(),exif_hfov=efov)
def corners(lo,hi):return np.array(list(product(*zip(lo,hi))))
def guide(source,camera,room,target,modules=()):
    from PIL import Image,ImageDraw
    im=Image.open(source).convert('RGB');im.thumbnail((1400,1400))
    draw=ImageDraw.Draw(im,'RGBA');w,h=im.size
    def line(a,b,col,lw):
        a,b=np.array(a),np.array(b)
        cam=np.array(camera['p'])
        z0,z1=(np.array([a,b])-cam)@(-basis(camera)[:,2])
        near=.09
        if max(z0,z1)<near:return
        if z0<near:a=a+(b-a)*(near-z0)/(z1-z0)
        if z1<near:b=b+(a-b)*(near-z1)/(z0-z1)
        xy,_=project(camera,[a,b],(w,h));draw.line(xy.flatten().tolist(),fill=col,width=lw)
    def wire(c,colour,lw=2):
        for i,p in enumerate(c):
            for d in (1,2,4):
                if i < (i^d):line(p,c[i^d],colour,lw)
    W,D,H=room
    for x in np.arange(0,W,.50):line([x,0,0],[x,D,0],(18,220,255,130),1)
    for y in np.arange(0,D,.50):line([0,y,0],[W,y,0],(18,220,255,130),1)
    wire(corners([0,0,0],room),(23,245,239,210),3)
    for idx,m in enumerate(modules):
        w0,d0,h0=m['size'];a=math.radians(m['yaw_deg'])
        R=np.array([[math.cos(a),math.sin(a),0],[-math.sin(a),math.cos(a),0],[0,0,1]])
        c=corners([-.5*w0,-.5*d0,0],[.5*w0,.5*d0,h0])@R+m['origin']
        col=(255,180,24,200) if idx%2==0 else (230,76,172,200)
        wire(c,col)
        p,z=project(camera,c.mean(0),(w,h))
        if z>0 and 0<=p[0]<w and 0<=p[1]<h:
            pos=tuple(p)
            draw.text(pos,m['id'],fill='white',stroke_width=3,stroke_fill='black',font_size=19,anchor='mm')
    im.save(target)
def orbit(target,offset,fov=62):
    p=np.array(target)+offset
    f=-np.array(offset,float);f/=np.linalg.norm(f)
    return dict(p=p.tolist(),yaw_deg=math.degrees(math.atan2(f[0],f[1])),
                down_deg=math.degrees(math.asin(-f[2])),roll_deg=0,hfov=fov)
