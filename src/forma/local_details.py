"""Select a few registered close-ups for checking weak image evidence.

This is a visual aid. It does not label omissions, modify any object, change
stage budgets or award points. Reference pixels only appear in the review.
"""
from PIL import Image,ImageDraw
import math
from .common import dump,read,sha

def attention(rows,limit=3):
    choices=[]
    for owner,group in rows.items():
        for key,record in group.items():
            b=record['target'];v=record.get('visible')
            width,height=b[2]-b[0],b[3]-b[1]
            if min(width,height)<=0 or max(width,height)>340:continue
            loss=1.
            if v is not None:
                # Compare extent in the subject's dominant direction. A thin
                # but fully traced object need not occupy many pixels.
                axis=0 if width>height else 1
                covered=min(b[axis+2],v[axis+2])-max(b[axis],v[axis])
                loss=1.-max(0.,covered)/max(width,height)
            if loss<.48:continue
            priority=loss*math.log1p(width*height)
            choices.append((priority,owner,key,dict(owner=owner,part=key,target=b,seen=v,pixels=record['pixels'])))
    selected=[];visited=set()
    for score,owner,key,row in sorted(choices,key=lambda x:(-x[0],x[1],x[2])):
        if owner in visited:continue
        selected.append(row);visited.add(owner)
        if len(selected)==limit:break
    return selected

def clip_box(row,aspect):
    b=row['target'];v=row.get('seen')
    if v is not None:
        both=[min(b[0],v[0]),min(b[1],v[1]),max(b[2],v[2]),max(b[3],v[3])]
        if max(both[2]-both[0],both[3]-both[1])<2*max(b[2]-b[0],b[3]-b[1],45):b=both
    width=min(1000.,max(75.,1.6*(b[2]-b[0]),1.55*(b[3]-b[1])*1.8/aspect))
    height=min(1000.,width*aspect/1.8)
    left=max(0.,min(1000.-width,.5*(b[2]+b[0]-width)))
    top=max(0.,min(1000.-height,.5*(b[3]+b[1]-height)))
    return [round(x,3) for x in (left,top,left+width,top+height)]

def sheet(root,source,visibility):
    choices=attention(visibility)
    if source and len(choices)<3 and any(part!='primary' and row.get('visible')
            for group in visibility.values() for part,row in group.items()):
        from .source_details import supplement
        with Image.open(source) as left,Image.open(root/'reference.png') as right:
            choices.extend(supplement(left,right,visibility,choices))
    if not choices:return []
    width,height=372,205
    page=Image.new('RGB',(2*width+16,(height+28)*len(choices)),'#f1f2f0')
    draw=ImageDraw.Draw(page)
    with Image.open(source)as left,Image.open(root/'reference.png')as right:
        for n,item in enumerate(choices):
            rect=clip_box(item,left.width/left.height)
            item['crop']=rect
            y=n*(height+28)
            draw.text((6,y+2),str(n+1)+'   '+item['owner']+' / '+item['part'],font_size=16,fill='#152e36')
            for j,pic in enumerate((left,right)):
                bounds=[round(a*b*.001) for a,b in zip(rect,pic.size*2)]
                patch=pic.crop(tuple(bounds)).convert('RGB')
                scale=min(width/patch.width,height/patch.height)
                w,h=max(1,round(patch.width*scale)),max(1,round(patch.height*scale))
                patch=patch.resize((w,h),Image.Resampling.LANCZOS)
                page.paste(patch,(4+(width+8)*j+(width-w)//2,y+23+(height-h)//2))
    dest=root/'detail_pairs.png'
    page.save(dest)
    dump(root/'detail_pairs.json',dict(rows=choices,sha256=sha(dest)))
    return choices

def review_views(root,source,visibility,pictures):
    rows=sheet(root,source,visibility)
    if rows:pictures.append((
        'Inspect these matching areas. Left original, right current. Recheck identity from the original, full outline, visible surface cues and plausible occlusion. A close bounding box can conceal a wrong shape or purpose. A difference in local detail alone is inconclusive. Estimated boxes can be wrong. A transparent surface can hide the depth projection while revealing the object in the actual image. Count as missing only if visually supported.',
        root/'detail_pairs.png',760))
    return rows

def owner_detail(root,owner,pictures):
    if not (root/'detail_pairs.json').exists():return None
    record=read(root/'detail_pairs.json')
    for item in record['rows']:
        if item['owner']==owner:
            if sha(root/'detail_pairs.png')!=record['sha256']:raise ValueError('detail record changed')
            pictures.append(('Matching photo and render, focus on the marked owner '+owner,root/'detail_pairs.png',760))
            return item
