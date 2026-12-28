"""Constructive geometry front end. This file is mounted read-only inside a networkless process.
Only this process runs model programs. All output is strictly data, in SI, Z-up.
"""
import sys, json, math, random, re, resource, ast, traceback
from math import sin,cos,radians,sqrt,atan2,pi,tau
O=(0.,0.,0.)
I=((1.,0.,0.),(0.,1.,0.),(0.,0.,1.))
B={};L=[];EXTRA={}
def vector(v,n=3,positive=False):
    v=list(map(float,v))
    if len(v)!=n or not all(math.isfinite(a) and abs(a)<=100 for a in v) or (positive and min(v)<=0):
        raise ValueError('invalid dimensions or point: '+str(v))
    return v
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def add(a,b):return [x+y for x,y in zip(a,b)]
def sub(a,b):return [x-y for x,y in zip(a,b)]
def mul(a,k):return [x*k for x in a]
def cross(a,b):return [a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]]
def unit(v):
    d=sqrt(dot(v,v));return mul(v,1/d)
def mv(R,p):return [dot(a,p) for a in R]
def mm(A,R):return [[dot(a,b) for b in zip(*R)] for a in A]
def rot(e=O):
    if isinstance(e,(int,float)):e=(0,0,e)
    if isinstance(e[0],(tuple,list)):return e
    x,y,z=map(radians,e);a,b,c,d,u,v=cos(x),sin(x),cos(y),sin(y),cos(z),sin(z)
    return [[u*c,u*d*b-v*a,u*d*a+v*b],[v*c,v*d*b+u*a,v*d*a-u*b],[-d,c*b,c*a]]
def basis(a,b):
    z=unit(sub(b,a))
    x=unit(cross((0,1,0) if abs(z[1])<.94 else (1,0,0),z))
    return list(zip(x,cross(z,x),z))
def ident(name):
    s=str(name)
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,48}',s):raise ValueError('use short ASCII identifiers: '+s)
    return s
def key(name):return cfg['id']+'_'+ident(name)
class Frame:
    def __init__(self,k,t=O,R=I,piece=None):self.k=k;self.t=t;self.R=R;self.piece=piece
    def pt(self,p):return add(self.t,mv(self.R,vector(p)))
    def r(self,e):return mm(self.R,rot(e))
def fetch(b):return B[b.k]
def frame(b,p=O,rot=O):return Frame(b.k,b.pt(p),b.r(rot),b.piece)
def part(b,name):
    """Attribute authored geometry to a surveyed rigid subassembly."""
    return Frame(b.k,b.t,b.R,ident(name))
def attributed(b,v):
    if b.piece:v['piece']=b.piece
    return v
def body(name,xyz=O,mass=2.,yaw=0.,*,friction=.70,com=None,support='auto',fixed=False):
    k=key(name)
    if mass<0 or not .04<=friction<=2.5:raise ValueError('invalid mass/friction')
    if k in B:raise ValueError('duplicate body '+k)
    if fixed:mass=0.
    if not 0<=mass<=2000:raise ValueError('bad mass')
    loc=add(cfg['origin'],mv(rot(cfg['yaw']),vector(xyz)))
    if hasattr(support,'k'):support=support.k
    B[k]=dict(id=k,module=cfg['id'],p=loc,R=mm(rot(cfg['yaw']),rot(yaw)),mass=float(mass),
              friction=float(friction),com=vector(com) if com is not None else None,support=support,
              joint=None,shapes=[],vis=[],root=k)
    return Frame(k)
def fixed(name,xyz=O,yaw=0.):return body(name,xyz,0.,yaw)
def link(parent,name,pivot,axis,limits,mass,kind,damping,stiffness,hold,yaw,com):
    b=body(name,O,mass,com=com,support=None)
    a=fetch(parent);d=fetch(b)
    if kind not in ('hinge','slide') or mass<=0:raise ValueError('bad link')
    p=parent.pt(pivot);R=parent.r(yaw)
    v={'X':(1.,0.,0.),'Y':(0.,1.,0.),'Z':(0.,0.,1.)}.get(axis.upper()) if isinstance(axis,str) else unit(axis)
    if v is None:raise ValueError('axis must be X, Y or Z')
    axis_vec=mv(parent.R,v)
    if damping<0 or stiffness<0:raise ValueError('negative drive')
    lo,hi=map(float,limits)
    if not (lo<=0<=hi and lo<hi):raise ValueError('rest position 0 must be within limits')
    if max(abs(lo),abs(hi))>(362 if kind=='hinge' else 10):raise ValueError('unreasonable travel')
    d.update(p=add(a['p'],mv(a['R'],p)),R=mm(a['R'],R),root=a['root'],
             joint=dict(parent=a['id'],type=kind,axis=axis_vec,pivot=p,low=lo,high=hi,damp=float(damping),
             spring=float(stiffness),hold=bool(hold),test='stroke' if hold else 'response',requires=[]))
    return b
def hinge(parent,name,pivot,axis='Z',limits=(0,100),mass=1.,*,damping=.85,stiffness=0.,hold=True,yaw=0,com=None):
    return link(parent,name,pivot,axis,limits,mass,'hinge',damping,stiffness,hold,yaw,com)
def slide(parent,name,pivot,axis='Y',limits=(-.3,0),mass=1.6,*,damping=18.,stiffness=0.,hold=True,yaw=0,com=None):
    return link(parent,name,pivot,axis,limits,mass,'slide',damping,stiffness,hold,yaw,com)
def action(child,mode='stroke',requires=()):
    j=fetch(child)['joint']
    if not j or mode not in ('stroke','response'):raise ValueError('expected a jointed child and stroke/response')
    j['test']=mode
    j['requires']=[v.k if hasattr(v,'k') else key(v) for v in requires]
    return child
def material(name,color,kind='paint',roughness=.5,metallic=0.,scale=.45):
    name=ident(name)
    if not re.fullmatch('#?[0-9A-Fa-f]{6}',color):raise ValueError('material color must be hex RRGGBB')
    EXTRA[name]=dict(name=name,color='#'+color.lstrip('#'),kind=kind,roughness=roughness,metallic=metallic,scale=scale)
    return name
def matid(mat):
    if not isinstance(mat,str):raise TypeError('material name required')
    if re.fullmatch('#[0-9A-Fa-f]{6}',mat):
        return material('rgb_'+mat[1:],mat)
    return ident(mat)
def geom(b,t,c,s,mat,e,col=False,**extra):
    d=fetch(b)
    v=dict(t=t,c=b.pt(c),s=vector(s,positive=True),R=b.r(e),mat=matid(mat),**extra)
    d['vis'].append(attributed(b,v))
    if col:proxy(b,c,s,e)
    return b
def proxy(b,c,s,rot=O):
    fetch(b)['shapes'].append(attributed(b,dict(c=b.pt(c),s=vector(s,positive=True),R=b.r(rot))))
def box(b,c,s,mat,r=.002,rot=O,col=True,grain='auto'):
    return geom(b,'box',c,s,mat,rot,col,r=max(0,min(float(r),min(s)*.49)),grain=grain)
def trim(b,c,s,mat,r=.001,rot=O,grain='auto'):return box(b,c,s,mat,r,rot,False,grain)
def cyl(b,c,r,h,mat,rot=O,col=True,bevel=.001,n=32):
    return geom(b,'cyl',c,[2*r,2*r,h],mat,rot,col,r=max(0,min(bevel,.47*h,.48*r)),n=min(12 if r<.0025 else 128,max(6,int(n))))
def ball(b,c,r,mat,col=False,rot=O):
    s=mul((r,r,r) if isinstance(r,(int,float)) else r,2)
    return geom(b,'ball',c,s,mat,rot,col)
def ring(b,c,r,t,mat,rot=O):
    return geom(b,'ring',c,[(r+t)*2,(r+t)*2,t*2],mat,rot,False,r=r,tube=t)
def rod(b,a,z,r,mat,col=False,n=18):
    return cyl(b,mul(add(a,z),.5),r,math.dist(a,z),mat,basis(a,z),col,0,n)
def beam(b,a,z,w,h,mat,r=.002,col=True):
    return box(b,mul(add(a,z),.5),[w,h,math.dist(a,z)],mat,r,basis(a,z),col)
def tube(b,pts,r,mat,closed=False,smooth=True):
    pts=[b.pt(p) for p in pts]
    if len(pts)<2 or not 0<r<1:raise ValueError('bad tube')
    fetch(b)['vis'].append(attributed(b,dict(t='tube',c=O,R=I,s=[1]*3,pts=pts,r=r,closed=closed,smooth=smooth,mat=matid(mat))))
def soft(b,c,s,mat,rot=O,col=True,style='pillow',seam=None):
    return geom(b,'soft',c,s,mat,rot,col,style=style,seam=matid(seam or mat))
def mesh(b,verts,faces,mat,smooth=False):
    vs=[b.pt(p) for p in verts]
    fs=[list(map(int,f)) for f in faces]
    if len(vs)>80000 or not fs or any(len(f)<3 or min(f)<0 or max(f)>=len(vs) for f in fs):
        raise ValueError('invalid mesh faces')
    fetch(b)['vis'].append(attributed(b,dict(t='mesh',c=O,s=[1]*3,R=I,verts=vs,faces=fs,mat=matid(mat),smooth=bool(smooth))))
def loft(b,levels,mat,n=32,power=2.,caps=True):
    verts=[];faces=[]
    for i,(x,y,z,rx,ry) in enumerate(levels):
        f=lambda u:math.copysign(abs(u)**(2./power),u)
        for j in range(n):
            t=tau*j/n;verts.append((x+rx*f(cos(t)),y+ry*f(sin(t)),z))
            if i>0:
                k=n*(i-1);a=k+j;d=k+(j+1)%n;faces.append((a,d,d+n,a+n))
    if caps:faces.extend([list(reversed(range(n))),list(range(len(verts)-n,len(verts)))])
    mesh(b,verts,faces,mat,True)
def label(b,c,text,height,mat,rot=(90,0,0),depth=.0003):
    return geom(b,'text',c,[height,height,depth],mat,rot,False,text=str(text)[:80])
def area(name,c,target,power,size,color=(1.,.97,.92)):
    w,h=(size,size) if isinstance(size,(int,float)) else size
    def wp(p):return add(cfg['origin'],mv(rot(cfg['yaw']),vector(p)))
    if math.dist(c,target)<.001 or min(color)<0 or max(color)>1:raise ValueError('light requires different target and linear RGB 0..1')
    L.append(dict(name=key(name),p=wp(c),target=wp(target),power=max(0,min(float(power),10000)),size=vector([w,h],2,True),color=vector(color)))
def roller(b,width,radius,friction=.34):
    """Collision envelope for a revolute X axle, cylinder rather than a box in PhysX."""
    if not (0<width<1 and 0<radius<1):raise ValueError('invalid wheel dimensions')
    proxy(b,O,(width,2*radius,2*radius))
    # Roller geometry and all link masses come from the authored program.
    if not .12<=friction<=1.5:raise ValueError('invalid rolling surface friction')
    fetch(b)['friction']=float(friction)
    fetch(b)['shapes'][-1]['type']='wheel'

def create():
    global cfg
    cfg=json.load(open('/work/params.json'))
    source=open('/work/build.py').read()
    resource.setrlimit(resource.RLIMIT_AS,(400*1024**2,400*1024**2))
    resource.setrlimit(resource.RLIMIT_CPU,(8,9))
    resource.setrlimit(resource.RLIMIT_FSIZE,(32*1024**2,32*1024**2))
    random.seed(cfg.get('seed',81))
    tree=ast.parse(source,filename='module.py')
    forbidden=(ast.Import,ast.ImportFrom,ast.Global,ast.Nonlocal,ast.With,ast.AsyncWith,ast.ClassDef)
    for node in ast.walk(tree):
        if isinstance(node,forbidden):raise ValueError(f'line {node.lineno}: imports and with/class not supported; math & random preloaded')
        if isinstance(node,ast.Attribute) and node.attr.startswith('_'):raise ValueError('private attribute')
        if isinstance(node,ast.Name) and node.id.startswith('__'):raise ValueError('reserved name')
    api='body fixed frame part hinge slide action material proxy box trim cyl ball rod beam ring tube soft loft mesh area label roller add sub mul dot unit sin cos pi tau sqrt radians math random'.split()
    import builtins
    safe={k:getattr(builtins,k) for k in 'zip enumerate range max min len list tuple dict sorted set sum abs reversed round next str int float bool pow all any map filter isinstance Exception ValueError print'.split()}
    safe['print']=lambda *a,**k:None
    ns={k:globals()[k] for k in api}
    ns.update(__builtins__=safe,W=cfg['room'][0],D=cfg['room'][1],H=cfg['room'][2])
    if cfg.get('open_program'):
        ns.update(w=cfg['size'][0],d=cfg['size'][1],h=cfg['size'][2],O=O,mat=material)
    exec(compile(tree,'module.py','exec'),ns,ns)
    if not B:raise ValueError('module generated no bodies, call your functions at top level')
    if cfg.get('open_program'):
        # Namespace finishes so independent object authors cannot overwrite
        # each other's palette. All bindings are checked after this step.
        for m in EXTRA.values():m['name']=key(m['name'])
        for b in B.values():
            for v in b['vis']:
                for q in ('mat','seam'):
                    if q in v and v[q] in EXTRA:v[q]=key(v[q])
    print(json.dumps(dict(bodies=list(B.values()),lights=L,materials=list(EXTRA.values())),allow_nan=False,separators=(',',':')))
if __name__=='__main__':create()
