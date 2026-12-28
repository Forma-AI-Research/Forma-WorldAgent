"""Expose only typed literals from this object's own generated source. No eval."""
import ast,math
from .dependency_graph import digest

def literal(n):
    if isinstance(n,ast.Constant) and type(n.value)in (float,int):return n.value
    if isinstance(n,ast.UnaryOp) and isinstance(n.op,ast.USub) and isinstance(n.operand,ast.Constant) and type(n.operand.value) in (int,float):
        return -n.operand.value

def name(n):
    if isinstance(n,ast.Name):return n.id
    if isinstance(n,ast.Constant)and isinstance(n.value,str):return n.value
    return ''

def slots(code):
    tree=ast.parse(code)
    src=code.encode('utf8').splitlines(keepends=True)
    offsets=[0]
    for s in src:offsets.append(offsets[-1]+len(s))
    result={}
    def bind(n,label,lo,hi):
        if n is None or n.lineno!=n.end_lineno:return
        v=literal(n)
        if v is None or not math.isfinite(v) or not lo<=v<=hi or lo>=hi:return
        start=offsets[n.lineno-1]+n.col_offset;stop=offsets[n.lineno-1]+n.end_col_offset
        ident='p'+str(start)
        result[ident]=dict(id=ident,field=label[:100],value=v,min=round(lo,7),max=round(hi,7),span=[start,stop])
    def vector(n,label,positive=False,radius=.025):
        if not isinstance(n,(ast.Tuple,ast.List)) or len(n.elts)!=3:return
        for axis,node in zip('xyz',n.elts):
            v=literal(node)
            if v is None:continue
            if positive:
                if v>.001:bind(node,label+'.'+axis,max(.0005,.80*v),min(1.2*v,v+.12))
            else:
                r=min(radius,max(.005,abs(v)*.12))
                bind(node,label+'.'+axis,v-r,v+r)
    for call in ast.walk(tree):
        if not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name):continue
        op=call.func.id;a=call.args;kw={w.arg:w.value for w in call.keywords}
        def arg(i,k):return a[i] if i<len(a) else kw.get(k)
        if op=='mat':
            label=name(arg(0,'name'))
            if label:
                bind(arg(3,'roughness'),'material.'+label+'.roughness',.025,1.)
                bind(arg(4,'metallic'),'material.'+label+'.metallic',0.,1.)
                bind(arg(5,'scale'),'material.'+label+'.scale',.01,5.)
        if op in ('body','fixed'):
            label=name(arg(0,'name'))
            if label:vector(arg(1,'xyz'),'body.'+label+'.position')
        if op in ('hinge','slide'):
            label=name(arg(1,'name'))
            if label:
                vector(arg(2,'pivot'),'joint.'+label+'.pivot',radius=.015)
                for kind in ('damping','stiffness'):
                    n=kw.get(kind);v=literal(n)
                    if v is not None and v>0:bind(n,'joint.'+label+'.'+kind,.65*v,1.45*v)
        if op in ('box','trim','soft') and len(a)>=4:
            label=op+'.'+name(a[0])+'.'+name(a[3])+'@'+str(call.lineno)
            vector(a[1],label+'.center',radius=.018)
            vector(a[2],label+'.size',True)
    return result

def manifest(code):
    return dict(source=digest(code),parameters=[{k:v for k,v in p.items() if k!='span'}for p in slots(code).values()])

def apply(code,allowed,edits):
    if not 1<=len(edits)<=6:raise ValueError('empty or excessive parameter set')
    available=slots(code);replaced=set();changes=[];buf=code.encode('utf8')
    for e in edits:
        k=e['id'];value=e['value'];p=allowed.get(k)
        if k in replaced or not p or p!=available.get(k):raise ValueError('stale, unknown or repeated slot')
        if type(value)not in (float,int) or not math.isfinite(value) or not p['min']<=value<=p['max']:
            raise ValueError('parameter outside allowed range')
        a,b=p['span'];v=round(value,7)
        if abs(v-p['value'])<1.e-7:raise ValueError('no change')
        changes.append((a,b,repr(v).encode('ascii')));replaced.add(k)
    for a,b,t in sorted(changes,reverse=True):buf=buf[:a]+t+buf[b:]
    out=buf.decode('utf8');ast.parse(out)
    return out
