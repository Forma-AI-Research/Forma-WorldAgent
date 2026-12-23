"""Compose a measured 30 fps film. Read every encoded frame back before release."""
import os,sys,re,math,time
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw,ImageFont
import imageio_ffmpeg as ff
from .common import read,dump,sha,require,BASE,HERE
def title(k):
    return ' '.join(re.sub(r'(?<=[a-z])(?=[A-Z])',' ',k.replace('_',' ')).upper().split())
def compose(frames,output,trace,pilot=False):
    mono='/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf'
    sans='/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'
    font=ImageFont.truetype(sans,19);meta=ImageFont.truetype(mono,14)
    clips=read(frames/'clips.json');data=read(trace/'shots.json')
    count=0;allshots=[];dark=[];boards=Image.new('RGB',(4*384,7*216))
    writer=ff.write_frames(str(output),(960,540),fps=30,codec='libx264',pix_fmt_in='rgb24',pix_fmt_out='yuv420p',
                     quality=None,macro_block_size=1,ffmpeg_log_level='error',output_params=['-crf','16','-preset','medium','-threads','8','-movflags','+faststart'])
    writer.send(None)
    try:
        for i,(clip,test) in enumerate(zip(clips,data)):
            N=len(clip['images'])
            require(test['id']==clip['id'] and (pilot or N==test['frames']),'film cut count')
            prev=None;first=None;peak=0.;seen=set()
            for j,name in enumerate(clip['images']):
                with Image.open(frames/name) as frame:im=frame.convert('RGB')
                require(im.size==(960,540),'wrong clip size')
                pix=np.asarray(im.resize((160,90)),float)
                if pix.std()<3 or pix.mean()<3:dark.append(count)
                if first is None:first=pix
                peak=max(peak,float(np.abs(pix-first).mean()))
                d=ImageDraw.Draw(im,'RGBA')
                label=title(clip['id'])[:53]
                end=max(298,min(916,int(d.textlength(label,font=font))+94))
                d.rounded_rectangle((24,22,end,83),radius=7,fill=(7,18,29,211))
                d.rounded_rectangle((35,33,39,72),2,fill=(108,233,206))
                d.text((54,29),label,font=font,fill='#f5fcff')
                typ='JOINT TRAVEL' if clip['action']=='cycle' else 'PHYSX DRAG'
                d.text((54,56),f'{i+1:02d} / 07    {typ}',font=meta,fill='#98e7d8')
                d.rounded_rectangle((755,486,935,518),6,fill=(7,18,29,199))
                d.text((768,493),'ISAAC SIM   120 Hz',font=meta,fill='#deeff5')
                for x in range(7):
                    left=x*137;right=left+135
                    d.rectangle((left,536,right,540),fill=(9,30,38,196))
                    if x<i:d.rectangle((left,536,right,540),fill='#88c2bd')
                    elif x==i:d.rectangle((left,536,left+135*(j+1)/N,540),fill='#4ff9d2')
                writer.send(np.asarray(im).tobytes())
                for v,n in enumerate([0,N//4,N//2,N-1]):
                    if n==j:boards.paste(im.resize((384,216),Image.Resampling.LANCZOS),(384*v,216*i))
                count+=1
            allshots.append(dict(id=clip['id'],frames=N,peak_image_change=peak,distinct=clip['distinct']))
    finally:writer.close()
    boards.save(output.with_name('motion_sheet.jpg'),quality=93,subsampling=0)
    reader=ff.read_frames(str(output))
    header=next(reader);n=sum(1 for _ in reader)
    require(n==count==(28 if pilot else 900) and abs(header['fps']-30)<.01,'bad decoded video frame count')
    require(not dark,'unreadable video frames '+str(dark[:20]))
    result=dict(passed=True,frames=n,fps=header['fps'],seconds=n/30,frame_size=header['size'],file=output.name,
                sha256=sha(output),source=sha(trace/'demo.npz'),cuts=allshots)
    dump(output.with_name('film.json'),result)
    return result
def movie(job,root,folder):
    frames=root/'frames'
    if getattr(job,'accelerated',False):
        job.process('render_motion',[sys.executable,'-m','forma.compute',root,'movie',folder],timeout=4200)
    else:
        job.process('render_motion',[sys.executable,HERE/'film.py',root,folder,frames],
                       timeout=9600,extra={'OMP_NUM_THREADS':'28','FORMA_THREADS':'28'})
    out=compose(frames,root/'motion.mp4',folder)
    job.event('film.verified',frames=out['frames'],seconds=out['seconds'],sha256=out['sha256'])
    return out
if __name__=='__main__':
    folder=Path(sys.argv[1])
    print(compose(folder/'pilot',folder/'sample.mp4',folder/'case/full',True))
