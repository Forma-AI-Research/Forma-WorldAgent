"""A second Blender process checks the persisted, internally packed document."""
import bpy,numpy as np,sys
from pathlib import Path
from forma.common import read,dump,sha,sha_bytes,require
root=Path(sys.argv[1]).resolve()
bpy.ops.wm.open_mainfile(filepath=str(root/'scene.blend'),load_ui=False,use_scripts=False)
sc=read(root/'scene.json')
packs={Path(i.filepath).name:sha_bytes(i.packed_file.data) for i in bpy.data.images if i.packed_file}
mats=read(root/'textures.json')
ref={Path(i['file']).name:i['sha256'] for rec in mats.values() for i in rec.values()}
require(packs==ref,'packed image mismatch')
bpy.context.view_layer.update()
for b in sc['bodies']:
    o=bpy.data.objects[b['id']]
    require(np.allclose(o.matrix_world.translation,b['p'],atol=1e-5),'wrong origin '+b['id'])
    require(np.allclose(o.matrix_world.to_3x3(),b['R'],atol=1e-5),'wrong attitude '+b['id'])
    if b['joint']:require(o.parent.name==b['joint']['parent'],'joint parent')
with np.load(root/'meshes.npz',allow_pickle=False) as geo:
    infos=read(root/'meshes.json')
    for info in infos:
        ob=bpy.data.objects[info['obj']];key=info['key']
        require(ob.parent.name==info['body'] and ob.data.materials[0].name==info['mat'],'material/body')
        require(len(ob.data.polygons)==len(geo[key+'f']),'triangles changed')
        verts=np.empty(3*len(ob.data.vertices),dtype=np.float32)
        ob.data.vertices.foreach_get('co',verts)
        require(np.array_equal(verts,geo[key+'v'].ravel()),'vertex changed')
require(not bpy.data.libraries and not bpy.data.texts,'linked data or embedded script')
dump(root/'blend_check.json',dict(passed=True,blender=bpy.app.version_string,bodies=len(sc['bodies']),mesh_objects=len(infos),
                         packed=len(packs),images=packs,sha256=sha(root/'scene.blend')))
print('PACKED_OK',len(packs))
