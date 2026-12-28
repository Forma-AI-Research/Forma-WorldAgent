"""Standalone neutral-light open/closed inspection of the exact delivery meshes."""
from base64 import b64encode
from io import BytesIO
from collections import defaultdict
from html import escape
import numpy as np
from .structure import Meshes,view_axes,picture
from .common import read,atomic,sha

STYLE="""*{box-sizing:border-box}body{margin:0;background:#f3f3ef;color:#182e32;font:16px/1.62 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1380px;padding:32px 4%;margin:auto}h1{font-size:clamp(26px,3vw,40px);letter-spacing:-1px;margin:0 0 8px}p{max-width:80ch}
small,.meta{color:#526970;font-size:14px}.meta{font-family:ui-monospace,monospace;overflow-wrap:anywhere}section{padding:22px 0 8px;border-top:1px solid #a1b1b6}
h2{margin:0;font-size:22px}h3{margin:6px 0;font-size:18px}article{background:white;padding:14px;border-radius:12px;margin-bottom:16px}
figure{margin:0;min-width:0}img{max-width:100%;display:block;margin:auto;border-radius:7px;cursor:zoom-in}
.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px}figcaption{font-size:14px;font-weight:600;padding:7px 0}
nav{display:flex;flex-wrap:wrap;gap:6px;margin:20px 0}a{color:#175b55;border-radius:4px;background:#dce8e4;text-decoration:none;padding:5px 10px}
a:hover,a:focus{background:#b6d5cb}nav a{font-size:14px}article:target{outline:3px solid #3a947b}article p{margin:8px 0}
header{border-left:4px solid #257465;padding-left:20px}summary{cursor:pointer}strong{color:#16574b}dialog{border:0;border-radius:12px;max-width:96vw;padding:12px}
dialog::backdrop{background:#081618c9}dialog img{cursor:zoom-out;width:min(1020px,88vw);max-height:84vh;object-fit:contain}button{font:inherit;padding:4px 13px;background:#154e48;color:white;border:0;border-radius:4px}
@media(max-width:735px){.grid{display:block}figure{margin-top:10px}main{padding:17px}section{padding-top:10px}}
@media print{article{break-inside:avoid}nav,dialog{display:none}}"""
ROLES={'door':'Hinged door or lid','sliding':'Sliding panel','drawer':'External drawer','bin':'Internal pullout'}
def figure(geo,orientation,framing,label):
    buffer=BytesIO()
    picture(geo,*orientation,(706,526),framing=framing).save(buffer,'PNG',compress_level=3)
    uri='data:image/png;base64,'+b64encode(buffer.getvalue()).decode('ascii')
    return '<figure><img loading="lazy" tabindex="0" alt="'+escape(label)+'" src="'+uri+'"><figcaption>'+escape(label)+'</figcaption></figure>'

def geometry(mesh,parent,poses,collision=False,active=None):
    result=[]
    for name,b in mesh.boxes.items.items():
        if b['root']!=parent:continue
        for v,f,c in mesh.geo(name,collision,poses):
            if collision:c='#CE7728' if name==active else ('#689e93' if b['joint'] else '#8292a8')
            result.append((v,f,c))
    return result

def describe(record):
    facts=[]
    if record.get('error'):return 'Incomplete measurements for this view. See report.json.'
    path=record.get('sample_corridor_whd_mm')
    if path:
        facts.append('Estimated front clearance of '+' × '.join(str(round(v)) for v in path)+' mm (width × height × depth)')
    elif record['role'] in ('drawer','bin'):
        tray=record.get('tray_whd_mm')
        if tray:
            facts.append('Estimated internal drawer clearance of '+' × '.join(str(round(v)) for v in tray)+' mm (width × height × depth)')
        top=record.get('top_access_whd_mm')
        if top:
            facts.append('Estimated rectangular clearance from above when extended is '+' × '.join(str(round(v)) for v in top)+' mm (width × height × depth)')
        elif 'top_access_whd_mm' in record:
            facts.append('No continuous overhead access was found when extended. Check for obstructions and consider the intended use')
        for label,kind in [('Visible mesh','mesh'),('Collider','collision')]:
            values=record.get(kind,{}).get('from_top_center',{}).get('p10_p50_p90_mm',[])
            if values:facts.append(label+' median depth measured downward at the center is about '+str(round(values[1]))+' mm')
    else:facts.append('No straight access path was found. Consider the intended use and motion')
    return '. '.join(facts)+'.'

def build(root,info,dest):
    doc=info.get('structure')
    if not doc or not (doc['openings'] or doc['structures']):return
    spec=read(root/'scene.json')
    mesh=Meshes(spec,root)
    rows=defaultdict(list);members=defaultdict(list);refs=defaultdict(list)
    for r in doc['openings']:rows[r['parent']].append(r)
    for r in doc['structures']:members[r['id']].append(r)
    for p in info.get('visual',{}).get('opened',[]):refs[p['module']+'_'+p['parent']].append(p['judgment'])
    head='<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Structure inspection</title><style>'+STYLE+'</style><main>'
    head+='<header><div class="meta">FORMA / '+escape(root.name)+' / USD '+sha(root/'scene.usd')[:16]+'</div><h1>Inspect motion and internal structure</h1>'
    head+='<p>The views show the exported assembly at its joint limits, with prerequisite doors opened first. Orange marks the selected part, green marks other moving parts, and blue-gray marks the supporting body. Select an image to enlarge it.</p>'
    head+='<p class="meta">These neutral-light views show geometry. See the report for physics results. Dimensions are estimated from one image and sampled geometry. Rectangular clearance requires free space in both the visible mesh and colliders. Actual fit and rated capacity remain untested. Some designs have no straight access path.</p></header>'
    content=[];links=[]
    try:
        for i,parent in enumerate(dict.fromkeys([*rows,*members])):
            if parent not in mesh.boxes.items:continue
            title=escape(parent)
            links.append('<a href="#p%d">%s</a>'%(i,title))
            content.append('<section id="p%d"><h2>%s</h2>'%(i,title))
            for review in dict.fromkeys(refs[parent]):content.append('<p>Review '+escape(review)+'</p>')
            rest=geometry(mesh,parent,None)
            if not rest:continue
            if members[parent]:
                R=np.array(mesh.boxes.items[parent]['R'])
                content.append('<article><h3>Connections and reverse views</h3><div class="grid">')
                for label,d in [('Front',[.57,-1,.29]),('Back',[-.61,1,.39]),('Top',[.27,-.36,1])]:
                    content.append(figure(rest,(R@d,[0,0,1]),None,label))
                content.append('</div>')
                for item in members[parent]:
                    content.append('<p><strong>'+escape(item['piece'])+'</strong> '+escape(item['description'])+' · %d visible elements and %d colliders</p>'%(item['elements'],item['colliders']))
                content.append('</article>')
            for record in rows[parent]:
                key=record['id']
                role=record['role']
                claim=next((h for h in doc['hypotheses'] if h['module']+'_'+h['parent']==parent and
                            key in [h['module']+'_'+q for q in h['children']]),None)
                content.append('<article id="item-'+escape(key)+'"><h3>'+ROLES.get(role,'Moving part')+' · '+escape(key)+'</h3>')
                if not record.get('error'):
                    opened=mesh.opened(key)
                    _,direction,up=view_axes(mesh,key,role in ('drawer','bin'),opened)
                    view=geometry(mesh,parent,opened)
                    proxies=geometry(mesh,parent,opened,True,key)
                    frame=rest+view+proxies
                    content.append('<div class="grid">')
                    for geo,label in [(rest,'Closed'),(view,'Open'),(proxies,'Open with colliders')]:
                        content.append(figure(geo,(direction,up),frame,label))
                    content.append('</div>')
                def related_links(keys):
                    return ', '.join('<a href="#item-'+escape(k)+'">'+escape(k)+'</a>' for k in keys)
                if record.get('requires'):
                    content.append('<p><b>Opening order</b> Open '+related_links(record['requires'])+' before moving this part.</p>')
                if record.get('reveals'):
                    content.append('<p><b>Accessible when open</b> '+related_links(record['reveals'])+'. Gaps around a door may allow movement. Check the purpose and accessibility of the inner part.</p>')
                if claim:
                    need={'yes':'Likely usable for storage','no':'Usually unsuitable for storage','uncertain':'Storage capacity uncertain from the photo alone'}
                    content.append('<p><b>Estimated purpose and construction</b> '+need.get(claim.get('accepts'),'Unconfirmed')+' · '+escape(' · '.join(claim.get(k,'') for k in ('purpose','construction','space','basis')))+'</p>')
                content.append('<p><b>Geometry measurements</b> '+describe(record)+'</p></article>')
            content.append('</section>')
    finally:mesh.arrays.close()
    if not content:return
    tail="""</main><dialog><img alt="Enlarged view"><button>Close</button></dialog><script>
    const modal=document.querySelector("dialog")
    for(const im of document.querySelectorAll("figure img")){
      function show(){modal.querySelector("img").src=im.src;modal.showModal()}
      im.onclick=show;im.onkeydown=e=>{if(e.key==="Enter")show()}
    }
    modal.onclick=()=>modal.close()
    </script></html>"""
    atomic(dest/'openings.html',head+'<nav>'+''.join(links)+'</nav>'+''.join(content)+tail)
