"""Seamless procedural albedo, roughness and relief, in metric UV space."""
import hashlib, math
from pathlib import Path
import numpy as np
from scipy.ndimage import map_coordinates,gaussian_filter
from PIL import Image,ImageColor
from .common import require,stem,dump,sha,encode

KINDS=('paint','plaster','concrete','wood','veneer','planks','tile','stone','metal','brushed','chrome',
       'plastic','rubber','fabric','linen','leather','carpet','ceramic','glass','screen','light','paper','mirror','sheer','resilient','seamed','marble')
def check_mat(m):
    stem(m['name'])
    ImageColor.getrgb(m['color'])
    require(m['kind'] in KINDS,'unknown type '+str(m['kind']))
    require(0<=m['roughness']<=1 and 0<=m['metallic']<=1 and .008<=m['scale']<=20,'invalid texture parameters')
def field(m,dim):
    check_mat(m)
    n=dim
    y,x=np.indices((n,n),np.float32)/n
    # Color, reflectance and measured gain edits leave the physical pattern
    # in place across revisions, including the roughness and relief channels.
    identity=[m['name'],m['kind'],float(m['scale'])]
    rng=np.random.default_rng(int(hashlib.sha256(encode(identity).encode()).hexdigest()[:12],16))
    contrast=float(np.clip(m.get('detail_gain',1.),.40,2.4))
    seam_gain=float(np.clip(m.get('seam_gain',1.),.42,2.1))
    def noise(a,b=None):
        b=b or a
        v=rng.standard_normal((b,a)).astype(np.float32)
        return map_coordinates(v,[y*b,x*a],order=3,mode='grid-wrap')
    pi=math.pi;kind=m['kind'];sn=np.sin
    grain=rng.standard_normal(x.shape).astype(np.float32)
    base=np.asarray(ImageColor.getrgb(m['color']),np.float32)
    broad=noise(5)*.64+noise(14)*.27+noise(37)*.09
    mod=grain*.007;relief=grain*.025;rough=grain*.01
    tint=np.zeros((1,1,3),dtype=np.float32)
    if kind in ('wood','veneer','planks'):
        plank=kind=='planks'
        rows=7
        row=np.floor(y*rows).astype(int)
        phase=y+.002*noise(4,13)+.005*noise(2,5)
        if plank:phase+=rng.random(rows)[row]*.33
        # Gently warped fibre bands avoid ruler-straight stripes at grazing angles.
        phase+=.007*noise(1,8)+.004*noise(3,24)
        wave=sn(2*pi*phase*26+.72*broad)
        fine=sn(2*pi*phase*86+wave*1.1)
        fr=noise(3,80)*.35+noise(16,172)*.31+noise(50,210)*.23
        # Broken vessel lines and long, non-periodic rays provide most
        # contrast. The broad ring spacing stays below the pore contrast.
        rays=noise(4,126)+.5*noise(13,289)
        streaks=.215*wave+.136*fine+fr*.52+.48*rays
        a=.048 if kind=='wood' else .037
        mod+=a*streaks+.010*noise(4,13)+.014*grain
        mod-=np.maximum(0,-wave-.76)**1.4*.074
        tint=streaks[:,:,None]*[1.4,-.26,-2.2]
        relief+=fr*.092+wave*.009+fine*.016+.038*rays
        rough+=fr*.038
        if not plank:
            pores=noise(20,315)
            mod+=.014*pores-.045*np.maximum(.0,pores-1.06)
            relief+=.023*pores
        if plank:
            col=x*2+row*.423
            d=np.minimum(abs((col+.5)%1-.5)*.5,abs((y*rows+.5)%1-.5)/rows)
            seam=np.clip(1.06-1.2*d*n,0,1)
            mod+=rng.normal(0,.027,(rows,2))[row,np.floor(col).astype(int)%2]-.19*seam
            relief-=seam*1.15
    elif kind in ('tile','stone','ceramic','marble'):
        vein=np.exp(-abs(2*broad+noise(11)*.19+noise(28)*.043+noise(65)*.018)*26)
        mod+=.014*broad-.065*vein+grain*.006
        relief+=.025*broad-.09*vein
        rough+=.013*broad+.07*vein
        if kind=='tile':
            # Glazed tile without unrequested marble rings. Mortar width
            # stays in metric range for large and small formats.
            mod=.006*broad+.008*grain
            relief=.012*broad+.016*grain
            rough=.009*broad+.006*grain
            d=np.minimum(np.minimum(x,1-x),np.minimum(y,1-y))
            seam=np.clip(.62+(.00125/m['scale']-d)*n,0,1)
            mod-=seam*.115*seam_gain/contrast
            rough+=seam*.11
            relief-=seam*.49
        elif kind in ('stone','marble'):
            mod+=noise(95)*.022+grain*.014-.045*vein
            if kind=='marble':
                # Mineral seams and softer secondary fractures with metric UV pitch.
                mod=.010*grain+.012*broad
                trace=x-y+noise(3)*.057+noise(9)*.019+noise(51)*.0038
                s=np.abs(sn(pi*trace))
                core=np.exp(-s*31)
                branch=np.exp(-np.abs(sn(pi*(trace+.058*noise(6))))*65)
                haze=np.exp(-s*6)
                band=.60+np.clip(broad*.56,-.41,.36)
                fracture=np.clip(.47+.42*noise(11)+.23*noise(26)+.14*noise(113),.02,1.)
                inclusion=np.clip(.62*noise(17)+.22*noise(54)+.11*grain-.80,0.,1.)
                mod+=.013*noise(18)+.009*noise(42)-.053*inclusion
                # Long primary seams survive glancing views, with broken
                # secondary veins and fragments at a finer scale. The phase
                # wraps on both axes so adjacent UV repeats meet.
                faint=np.exp(-np.abs(sn(pi*(trace+.38+.09*noise(4))))*29)
                ribbon=np.exp(-s*14)
                mod-=(.54*core+.33*branch+.19*ribbon)*(.42+.58*band)*(.31+.69*fracture)
                mod-=.139*haze*band+.14*faint*np.clip(.56+noise(9)*.44,0,1)
                tint=((.58-haze)*broad-1.7*inclusion)[:,:,None]*[1.4,.15,-1.7]
                relief-=core*.064
                rough+=.028*haze
    elif kind in ('fabric','linen','carpet','sheer'):
        rep=max(12,min(n//4,round(m['scale']*(330 if kind=='linen' else 550))))
        u=(x*rep+.045*noise(12))*2*pi
        v=(y*rep+.06*noise(17))*2*pi
        warp=sn(u)*(.60+.4*sn(v/2)*sn(u/2))+sn(v)*(.6-.4*sn(v/2)*sn(u/2))
        if kind=='carpet':
            # Coarser flock clusters carry the fibre texture through mipmapping.
            clusters=noise(121,128);pile=noise(239,243)
            warp=.6*pile+.27*clusters+.57*grain
            fleck=np.clip((.16*clusters+.6*pile+.42*grain-1.09)*1.55,0,1)
            mod+=.013*clusters+.009*pile-.057*fleck
            relief+=.18*pile+.07*clusters-.30*fleck
        if kind in ('linen','fabric'):
            mod+=.015*noise(49,68)+.022*noise(117,161)
        mod+=warp*.048+noise(13)*.013+grain*.034
        relief+=warp*.42+grain*.105
        rough+=warp*.047
    elif kind in ('metal','brushed','chrome','mirror'):
        fine=noise(5,dim//2)
        f=.85 if kind=='brushed' else (.1 if kind=='metal' else .008)
        if kind=='brushed' and m['roughness']>.25:f=.345
        mod=f*(fine*.034+grain*.015+broad*.018)
        relief=f*(fine*.12+grain*.05)
        rough=f*(fine*.042+grain*.017)
    elif kind in ('paint','plaster','concrete','paper'):
        f={'paint':.22,'plaster':.45,'concrete':1.45,'paper':.5}[kind]
        mod=f*(.018*broad+.01*noise(54)+.014*grain)
        relief=f*(grain*.1+noise(75)*.09+noise(18)*.075)
        rough=f*(grain*.02+broad*.016)
    elif kind in ('plastic','rubber','leather'):
        f={'plastic':.2,'rubber':.67,'leather':1.3}[kind]
        crack=np.exp(-abs(noise(44)+noise(85)*.29)*6)
        mod=f*(.015*broad+.016*grain-.07*crack)
        relief=f*(grain*.08+noise(34)*.17-.37*crack)
        rough=f*grain*.03
    else:
        mod*=.02;rough*=.02;relief*=0.
    if kind in ('resilient','seamed'):
        # Embedded chips of different sizes remain visible after filtering.
        # Pigment lies below the wear layer: no bumpy gravel on a smooth sheet.
        def cluster(mm):
            z=gaussian_filter(rng.standard_normal(x.shape).astype(np.float32),
                              max(.46,mm*.001*n/m['scale']),mode='wrap')
            return z/max(1e-6,float(np.std(z)))
        fine=cluster(1.15)
        flecks=cluster(2.3)
        cloud=cluster(6.5)
        chips=np.clip((flecks+.17*grain+.13*cloud-1.98)*1.86,0,1)
        light=np.clip((fine-.15*cloud-1.56)*1.52,0,1)
        dots=np.clip((-fine+.14*grain-1.59)*1.77,0,1)
        mod=.006*broad+.007*cloud+.016*grain+.009*fine-.232*chips+.082*light-.127*dots
        mod-=mod.mean()
        tint=(chips-dots*.6+cloud*.08)[:,:,None]*[-6.,1.,5.]
        relief=.036*grain-.038*chips+.017*cloud
        rough=.011*broad+.026*grain+.021*chips+.012*fine
        if kind=='seamed':
            d=np.minimum(x,1.-x)
            seam=np.clip(.85+(.00076/m['scale']-d)*n,0,1)
            mod-=.237*seam*seam_gain/contrast
            relief-=.136*seam
            rough+=.043*seam
    if kind in ('linen','fabric') and m['roughness']>.58:
        folds=noise(5,19)+.22*noise(13,86)
        relief+=.18*folds
        mod+=.009*folds
    mod*=contrast
    color=np.clip(base[None,None,:]*(1+mod[:,:,None])+tint*contrast,1,255)
    gx=(np.roll(relief,-1,1)-np.roll(relief,1,1))*.36
    gy=(np.roll(relief,-1,0)-np.roll(relief,1,0))*.36
    normal=np.stack([-gx,gy,np.ones_like(gx)],2)
    normal=(normal/np.linalg.norm(normal,axis=2,keepdims=True)*.5+.5)*255
    return dict(color=color,rough=np.clip(m['roughness']+rough,.012,1)*255,normal=normal)

def bake(scene,root,cache):
    out=root/'textures';out.mkdir(exist_ok=True,parents=True)
    manifest={}
    import os,shutil
    def texture(m):
        res=768 if m['kind'] in ('wood','planks','tile','stone','fabric','linen','carpet','veneer','sheer') else (128 if m['kind'] in ('screen','mirror','light','glass','chrome') else 384)
        if m['kind'] in ('resilient','seamed','marble'):res=1024
        folder=cache/hashlib.sha256((encode(m)+str(res)+'p10').encode()).hexdigest()[:24]
        if not (folder/'ok').exists():
            folder.mkdir(parents=True,exist_ok=True)
            for k,v in field(m,res).items():
                Image.fromarray(np.round(v).astype('uint8')).save(folder/(k+'.png'),compress_level=4)
            (folder/'ok').write_text('ok')
        mat={}
        for k in ('color','normal','rough'):
            dest=out/(m['name']+'_'+k+'.png')
            src=folder/(k+'.png')
            if not dest.exists():
                try:os.link(src,dest)
                except OSError:shutil.copyfile(src,dest)
            mat[k]=dict(file=str(dest.relative_to(root)),sha256=sha(dest),size=res)
        return m['name'],mat
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=6) as workers:
        manifest=dict(workers.map(texture,scene['palette']))
    dump(root/'textures.json',manifest)
    return manifest
