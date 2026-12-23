"""Render camera-bordered details in a read-only Blender session."""
from pathlib import Path
import sys,os,json
import bpy
from forma.common import read
from forma.blender import render
def main(root):
    source=root/'draft.blend'
    if not source.exists():source=root/'scene.blend'
    bpy.ops.wm.open_mainfile(filepath=str(source),load_ui=False,use_scripts=False)
    sc=bpy.context.scene
    sc.render.threads_mode='FIXED';sc.render.threads=28;sc.render.use_persistent_data=True
    sc.render.use_border=True;sc.render.use_crop_to_border=True;sc.render.resolution_percentage=100
    aspect=read(root/'scene.json').get('aspect',4/3)
    for k,task in read(root/'focus/request.json').items():
        x0,y0,x1,y1=task['relative']
        sc.render.border_min_x=0;sc.render.border_min_y=0
        sc.render.border_max_x=x1;sc.render.border_max_y=1-y0
        sc.render.border_min_x=x0;sc.render.border_min_y=1-y1
        w=round(task['scale']*1760/2)*2;h=round(w/aspect/2)*2
        render(sc,root/'focus',k+'_candidate.png',w,h,10)
if __name__=='__main__':main(Path(sys.argv[1]).resolve())
