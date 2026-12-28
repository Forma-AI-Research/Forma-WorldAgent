"""Trusted headless Blender process. Only consumes validated scene data."""
import os,sys,json,math,time,traceback
from pathlib import Path
import numpy as np
import bpy
from mathutils import Matrix,Vector
from forma.common import read,dump,sha
from forma.geometry import triangulate,custom
from forma.optics import basis,focal,orbit

def cuda(scene):
    if os.getenv('FORMA_CUDA')=='0':
        scene.cycles.device='CPU'
        print('CPU_ENABLED',flush=True)
        return
    if os.getenv('FORMA_CUDA')!='1':return
    prefs=bpy.context.preferences.addons['cycles'].preferences
    prefs.compute_device_type='CUDA'
    prefs.refresh_devices()
    for device in prefs.devices:device.use=device.type=='CUDA'
    enabled=[d.name for d in prefs.devices if d.use]
    if len(enabled)!=1:raise RuntimeError('Expected one isolated Cycles CUDA device, got '+str(enabled))
    scene.cycles.device='GPU'
    print('GPU_ENABLED',enabled,flush=True)

def clear():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    scene.unit_settings.system='METRIC'
    scene.unit_settings.scale_length=1.
    scene.render.engine='CYCLES'
    scene.cycles.device='CPU'
    scene.render.threads_mode='FIXED'
    scene.render.threads=int(os.environ.get('FORMA_THREADS','28'))
    scene.cycles.use_denoising=True;scene.cycles.denoiser='OPENIMAGEDENOISE'
    scene.cycles.max_bounces=7;scene.cycles.diffuse_bounces=4
    scene.cycles.glossy_bounces=4;scene.cycles.transmission_bounces=5
    scene.cycles.transparent_max_bounces=8
    scene.cycles.sample_clamp_indirect=5
    scene.cycles.seed=71
    scene.render.film_transparent=False
    scene.render.resolution_percentage=100
    scene.render.image_settings.file_format='PNG'
    scene.render.image_settings.color_mode='RGB'
    scene.view_settings.view_transform='AgX'
    try:scene.view_settings.look='AgX - High Contrast'
    except:pass
    scene.world=bpy.data.worlds.new("Ambient")
    scene.world.use_nodes=True
    bg=scene.world.node_tree.nodes.get('Background')
    bg.inputs[0].default_value=(.83,.89,1,1)
    bg.inputs[1].default_value=.47
    return scene

def lens_scatter(scene,spec):
    """Optional mild optical diffusion of real scene highlights only."""
    strength=float(spec.get('lens_scatter',0.))
    if not strength:return
    tree=bpy.data.node_groups.new('Optical diffusion','CompositorNodeTree')
    scene.compositing_node_group=tree
    tree.interface.new_socket(name='Image',in_out='OUTPUT',socket_type='NodeSocketColor')
    src=tree.nodes.new('CompositorNodeRLayers');src.location=(-355,50)
    glow=tree.nodes.new('CompositorNodeGlare');glow.location=(0,50)
    for name,value in [('Type','Fog Glow'),('Quality','Medium'),('Threshold',2.15),
                       ('Strength',float(np.clip(strength,0.,.55))),('Size',.58),
                       ('Clamp',True),('Maximum',30.)]:
        glow.inputs[name].default_value=value
    out=tree.nodes.new('NodeGroupOutput');out.location=(320,50)
    tree.links.new(src.outputs['Image'],glow.inputs['Image'])
    tree.links.new(glow.outputs['Image'],out.inputs['Image'])
    scene.render.use_compositing=True

def surface(root,m):
    name=m['name'];mat=bpy.data.materials.new(name);mat.use_nodes=True
    mat['recipe']=json.dumps(m,sort_keys=True)
    nt=mat.node_tree;n=nt.nodes;add=nt.links.new
    bs=n.get('Principled BSDF');bs.location=(0,240);nt.nodes.get('Material Output').location=(395,240)
    rgb=[(int(m['color'][j:j+2],16)/255.)**2.2 for j in (1,3,5)]
    bs.inputs['Metallic'].default_value=m['metallic']
    bs.inputs['Roughness'].default_value=m['roughness']
    mat.diffuse_color=(*rgb,1.)
    mat.metallic=m['metallic'];mat.roughness=m['roughness']
    for i,kind in enumerate(('color','normal','rough')):
        path=root/'textures'/(name+'_'+kind+'.png')
        im=bpy.data.images.load(str(path),check_existing=True)
        im.colorspace_settings.name='sRGB' if i==0 else 'Non-Color'
        node=n.new('ShaderNodeTexImage');node.image=im;node.location=(-800,380-320*i)
        output=node.outputs['Color']
        if kind=='normal':
            nm=n.new('ShaderNodeNormalMap');nm.location=(-358,98)
            nm.inputs['Strength'].default_value=.64
            add(output,nm.inputs['Color']);add(nm.outputs['Normal'],bs.inputs['Normal'])
        else:add(output,bs.inputs['Base Color' if i==0 else 'Roughness'])
    if m['kind']=='sheer':
        # A translucent fabric scatters backlight without acting as a thick lens.
        bs.inputs['Alpha'].default_value=.49
        bs.inputs['Sheen Weight'].default_value=.26
        bs.inputs['Emission Color'].default_value=(*rgb,1.)
        bs.inputs['Emission Strength'].default_value=.27
        diffuse=n.new('ShaderNodeBsdfTranslucent')
        diffuse.inputs['Color'].default_value=(*rgb,1.)
        mix=n.new('ShaderNodeMixShader')
        mix.inputs[0].default_value=.22
        add(bs.outputs[0],mix.inputs[1]);add(diffuse.outputs[0],mix.inputs[2])
        add(mix.outputs[0],nt.nodes.get('Material Output').inputs['Surface'])
    if m['kind']=='glass':
        bs.inputs['Transmission Weight'].default_value=.87;bs.inputs['IOR'].default_value=1.47
        bs.inputs['Alpha'].default_value=.48
        if name=='diffuser':
            bs.inputs['Transmission Weight'].default_value=.28
            bs.inputs['Alpha'].default_value=.93
            bs.inputs['Coat Weight'].default_value=.33
            bs.inputs['Coat Roughness'].default_value=.20
        if name.endswith('_glass'):
            bs.inputs['Transmission Weight'].default_value=.94
            bs.inputs['Alpha'].default_value=.434
    if m['kind'] in ('paint','plastic') and m['roughness']<=.23:
        bs.inputs['Coat Weight'].default_value=.56
        bs.inputs['Coat Roughness'].default_value=.105
        bs.inputs['Specular IOR Level'].default_value=.64
    if m['kind']=='brushed':
        anis=bs.inputs.get('Anisotropic') or bs.inputs.get('Anisotropic IOR Level')
        if anis is not None:anis.default_value=.31
    if m['kind'] in ('screen','light'):
        bs.inputs['Emission Color'].default_value=(*rgb,1.)
        bs.inputs['Emission Strength'].default_value=.46 if m['kind']=='screen' else 2.6
    if m['kind'] in ('paint','plaster','rubber') and m['roughness']>=.62 and m['metallic']<.18:
        # Highly absorptive matte finishes should not mirror nearby emitters.
        bs.inputs['Specular IOR Level'].default_value=.225+.275*min(1.,max(rgb)/.11)
    if m['kind']=='light' and (name=='emitter' or name.endswith('_emitter')):bs.inputs['Emission Strength'].default_value=15.
    if m['kind'] in ('ceramic','leather','veneer'):bs.inputs['Coat Weight'].default_value=.16
    if m['kind'] in ('fabric','carpet','linen'):
        # Dielectric fibre layers have diffuse grazing sheen and soft highlights.
        bs.inputs['Sheen Weight'].default_value=.19 if m['kind']!='carpet' else .26
        bs.inputs['Specular IOR Level'].default_value=.23
    if m.get('emission_gain') is not None:
        bs.inputs['Emission Strength'].default_value*=m['emission_gain']
    return mat

def letters(o):
    c=bpy.data.curves.new('Type','FONT')
    c.body=o['text'];c.align_x='CENTER';c.align_y='CENTER'
    c.size=o['s'][0]*1.33;c.extrude=.5*o['s'][2];c.resolution_u=4
    obj=bpy.data.objects.new('Type',c);bpy.context.scene.collection.objects.link(obj)
    try:
        m=obj.to_mesh();m.calc_loop_triangles()
        if len(m.loop_triangles)==0:return None
        return custom([v.co[:] for v in m.vertices],[t.vertices[:] for t in m.loop_triangles],False)
    finally:
        obj.to_mesh_clear();bpy.data.objects.remove(obj,do_unlink=True)
        bpy.data.curves.remove(c)

def create_mesh(name,mat,collection,base,points,tri,uv,norm):
    mesh=bpy.data.meshes.new(name)
    mesh.vertices.add(len(points));mesh.vertices.foreach_set('co',points.ravel())
    mesh.loops.add(tri.size);mesh.loops.foreach_set('vertex_index',tri.ravel())
    mesh.polygons.add(len(tri));mesh.polygons.foreach_set('loop_start',np.arange(0,tri.size,3,dtype=np.int32))
    mesh.update(calc_edges=True)
    mesh.uv_layers.new(name='UVMap').data.foreach_set('uv',uv[tri.ravel()].ravel())
    mesh.materials.append(mat)
    mesh.polygons.foreach_set('use_smooth',np.ones(len(tri),np.bool_))
    mesh.normals_split_custom_set_from_vertices(norm.tolist())
    mesh.update()
    obj=bpy.data.objects.new(name,mesh);collection.objects.link(obj)
    obj.parent=base
    return obj
def snapshot(mesh,idx,out):
    # Evaluated corner order is authoritative, including split normals and seams.
    mesh.calc_loop_triangles()
    assert len(mesh.loop_triangles)==len(mesh.polygons)
    nv=len(mesh.vertices);nf=len(mesh.loop_triangles)
    v=np.empty(nv*3,'f');f=np.empty(nf*3,'i');n=np.empty(nf*9,'f');u=np.empty(nf*6,'f')
    mesh.vertices.foreach_get('co',v);mesh.loop_triangles.foreach_get('vertices',f)
    mesh.corner_normals.foreach_get('vector',n)
    mesh.uv_layers.active.data.foreach_get('uv',u)
    assert np.isfinite(n).all() and np.isfinite(v).all() and np.isfinite(u).all()
    out[idx+'v']=v.reshape(-1,3);out[idx+'f']=f.reshape(-1,3)
    out[idx+'n']=n.reshape(-1,3);out[idx+'u']=u.reshape(-1,2)
    return nf

def transform(b):
    M=Matrix(b['R']).to_4x4();M.translation=Vector(b['p']);return M
def cam_pose(cam,c):
    M=Matrix(basis(c)).to_4x4();M.translation=Vector(c['p'])
    cam.matrix_world=M;cam.data.type='PERSP';cam.data.sensor_fit='HORIZONTAL'
    cam.data.sensor_width=36;cam.data.lens=focal(c)
    cam.data.clip_start=.015;cam.data.clip_end=120.
def lamp(scene,l):
    data=bpy.data.lights.new(l['name'],'AREA')
    data.energy=l['power'];data.shape='RECTANGLE';data.size=l['size'][0];data.size_y=l['size'][1]
    data.color=l['color'];obj=bpy.data.objects.new(l['name'],data)
    scene.collection.objects.link(obj)
    # Broad fill panels represent incoming illumination. The glass, aperture
    # and luminous geometry already supply their own visible reflections.
    if min(l['size'])>=.64:obj.visible_glossy=False
    obj.location=l['p'];obj.rotation_euler=(Vector(l['target'])-Vector(l['p'])).to_track_quat('-Z','Y').to_euler()
    return obj
def render(scene,root,name,w,h,spp):
    scene.render.resolution_x=int(w);scene.render.resolution_y=int(h)
    scene.cycles.samples=spp;scene.cycles.use_adaptive_sampling=spp>=12;scene.cycles.adaptive_threshold=.025
    scene.render.filepath=str(root/name)
    bpy.ops.render.render(write_still=True)
    print('RENDER',name,sha(root/name),flush=True)

def radiance(root,sc,mats,lights,groups):
    """Small linear Cycles exposures for photometric fitting. No photo is
    transferred here. Only downsampled radiance and meter readings return."""
    from forma.lighting import read_pixels
    background=sc.world.node_tree.nodes.get('Background').inputs[1]
    sockets={k:m.node_tree.nodes.get('Principled BSDF').inputs['Emission Strength'] for k,m in mats.items()}
    params=[]
    for g in groups:
        q=[]
        if g['type']=='ambient':q.append((background,'default_value',background.default_value))
        if g['type']=='emission':
            for name in g['names']:
                p=sockets[name];q.append((p,'default_value',p.default_value))
        if g['type']=='area':
            for name in g['names']:
                p=lights[name].data;q.append((p,'energy',p.energy))
        params.append(q)
    W,H=read(root/'lighting_input.json')['size']
    settings=sc.render.image_settings
    sc.render.use_persistent_data=True
    sc.render.dither_intensity=0.
    sc.render.resolution_x=W;sc.render.resolution_y=H
    sc.cycles.samples=6;sc.cycles.use_adaptive_sampling=False
    sc.cycles.use_denoising=True
    def pixels(path,srgb=False):
        im=bpy.data.images.load(str(path),check_existing=False)
        try:
            if srgb:im.colorspace_settings.name='Non-Color'
            a=np.empty(W*H*4,dtype=np.float32)
            im.pixels.foreach_get(a)
            return a.reshape((H,W,4))[::-1,:,:3].copy()
        finally:
            bpy.data.images.remove(im)
    layers=[];tone=[];all_channels=None
    for selector in range(-1,len(groups)):
        for i,group in enumerate(params):
            for obj,prop,level in group:
                setattr(obj,prop,level if selector in (-1,i) else 0.)
        sc.view_settings.exposure=0.
        settings.file_format='OPEN_EXR';settings.color_mode='RGB';settings.color_depth='32'
        out=root/'_meter.exr'
        sc.render.filepath=str(out)
        bpy.ops.render.render(write_still=True)
        linear=np.maximum(pixels(out),0.)
        if selector<0:
            all_channels=read_pixels(linear)
            raw=linear.mean(2)
            settings.file_format='PNG';settings.color_mode='RGB';settings.color_depth='8'
            for stops in (-4,-2,0,2,4):
                sc.view_settings.exposure=float(stops)
                png=root/'_display.png'
                bpy.data.images['Render Result'].save_render(str(png),scene=sc)
                output=pixels(png,True).mean(2)
                if stops==0:base=read_pixels(output)
                keep=(raw>.000004)&np.isfinite(raw)&np.isfinite(output)
                tone.append(np.stack((np.log2(raw[keep])+stops,output[keep]),axis=1))
        else:layers.append(read_pixels(linear))
    from forma.lighting import response_curve
    curve=response_curve(np.concatenate(tone))
    np.savez_compressed(root/'radiance.npz',basis=np.stack(layers),joint=all_channels,
                        display=base,curve=curve)
    print('LIGHT_MEASURED',len(groups),W,H,'brightness',round(float(base.mean()),5),flush=True)

def main(root,mode):
    spec=read(root/'scene.json');sc=clear();final=mode=='final'
    sc.view_settings.exposure=spec['exposure']
    mlist={m['name']:m for m in spec['palette']}
    mats={k:surface(root,m) for k,m in mlist.items()}
    nodes={};collections={};parts={};mesh_list=[];arrays={};world={}
    for b in spec['bodies']:
        module=b['module'];key=b['id']
        if module not in collections:
            coll=collections[module]=bpy.data.collections.new(module)
            sc.collection.children.link(coll)
        coll=collections[module]
        ob=nodes[key]=bpy.data.objects.new(key,None);coll.objects.link(ob)
        ob.empty_display_size=.042;ob.empty_display_type='PLAIN_AXES'
        ob.rotation_mode='QUATERNION'
        ob['mass_kg']=b['mass'];ob['contact_friction']=b['friction']
        ob['role']='joint' if b['joint'] else ('fixed' if not b['mass'] else 'free')
        world[key]=M=transform(b)
        if b['joint']:
            j=b['joint'];par=j['parent'];ob.parent=nodes[par]
            ob.matrix_basis=world[par].inverted()@M
            ob['joint']=json.dumps(j);ob['axis_in_parent']=j['axis']
            ob['travel_limit']=[j['low'],j['high']]
            axis=np.array(j['axis']);a=int(abs(axis).argmax())
            if abs(axis[a])>.99999 and abs(np.array(ob.rotation_quaternion)[0])>.99999:
                hinge=j['type']=='hinge';u=ob.constraints.new('LIMIT_ROTATION' if hinge else 'LIMIT_LOCATION')
                u.owner_space='LOCAL';u.name='Travel'
                for i,xyz in enumerate('xyz'):
                    x,y=sorted([j['low']*axis[i],j['high']*axis[i]])
                    if hinge:
                        setattr(u,'use_limit_'+xyz,True)
                        setattr(u,'min_'+xyz,math.radians(x));setattr(u,'max_'+xyz,math.radians(y))
                    else:
                        setattr(u,'use_min_'+xyz,True);setattr(u,'use_max_'+xyz,True)
                        setattr(u,'min_'+xyz,ob.location[i]+x);setattr(u,'max_'+xyz,ob.location[i]+y)
        else:ob.matrix_world=M
        for mat,v,f,u,n in triangulate(b,mlist,letters):
            name='geo%04d'%len(mesh_list)
            obj=create_mesh(key+'__'+mat,mats[mat],coll,ob,v,f,u,n)
            mesh_list.append(dict(body=key,mat=mat,key=name,obj=obj.name))
    bpy.context.view_layer.update()
    dg=bpy.context.evaluated_depsgraph_get()
    for info in mesh_list:
        obj=bpy.data.objects[info['obj']]
        ev=obj.evaluated_get(dg)
        if max(abs(np.asarray(ev.matrix_world)-np.asarray(world[info['body']])).flat)>1e-4:raise ValueError('Blender transform mismatch '+obj.name)
        info['triangles']=snapshot(ev.data,info['key'],arrays)
    dump(root/'meshes.json',mesh_list);np.savez(root/'meshes.npz',**arrays)
    print('MESHES',len(mesh_list),sum(o['triangles'] for o in mesh_list))
    del arrays
    if mode=='mesh':return
    cam=bpy.data.objects.new('Reference',bpy.data.cameras.new('Reference'))
    sc.collection.objects.link(cam);sc.camera=cam
    cam_pose(cam,spec['camera'])
    env=sc.world.node_tree.nodes.get('Background')
    env.inputs[1].default_value*=spec.get('sky_gain',1.)
    if 'sky_color' in spec:env.inputs[0].default_value=(*spec['sky_color'],1.)
    lights={l['name']:lamp(sc,l) for l in spec['lights']}
    if mode=='balance':
        cuda(sc)
        radiance(root,sc,mats,lights,read(root/'lighting_input.json')['groups'])
        return
    lens_scatter(sc,spec)
    w=2304 if final else (600 if mode=='smoke' else 1216)
    h=int(round(w/spec.get('aspect',4/3)/2))*2
    if final:
        sc.cycles.samples=64;sc.render.resolution_x=w;sc.render.resolution_y=h
        sc.render.filepath='//outputs/reference.png'
        bpy.context.preferences.filepaths.save_version=0
        for im in bpy.data.images:
            if im.source=='FILE' and im.filepath:
                im.pack();im.filepath='//textures/'+Path(im.filepath).name
        for screen in bpy.data.screens:
            for a in screen.areas:
                if a.type=='VIEW_3D':
                    a.spaces.active.region_3d.view_perspective='CAMERA'
                    a.spaces.active.overlay.show_overlays=False
                    a.spaces.active.shading.color_type='MATERIAL'
        bpy.ops.wm.save_as_mainfile(filepath=str(root/'scene.blend'),relative_remap=False,compress=True)
    elif mode=='draft':
        bpy.context.preferences.filepaths.save_version=0
        if 'FORMA_CUDA' in os.environ:
            for im in bpy.data.images:
                if im.source=='FILE' and im.filepath:
                    im.pack();im.filepath='//textures/'+Path(im.filepath).name
        bpy.ops.wm.save_as_mainfile(filepath=str(root/'draft.blend'),relative_remap=False,compress=True)
    cuda(sc)
    render(sc,root,'reference.png',w,h,32 if final else (3 if mode=='smoke' else 8))
    if final:
        for i,c in enumerate(spec.get('views',[])[:3]):
            cam_pose(cam,c)
            render(sc,root,'detail_%02d.png'%(i+1),1360,1020,19)
    W,D,H=spec['room']
    for key in spec.get('hide_top',[]):
        if key in collections:collections[key].hide_render=True
    # Top view is a construction/placement review.
    sc.render.use_compositing=False
    cam_pose(cam,orbit([W/2,D/2,0],[0,0,max(6,H+3)]))
    cam.data.type='ORTHO';cam.data.ortho_scale=max(W,D)*1.065
    sc.world.node_tree.nodes.get('Background').inputs[1].default_value=.75
    sc.view_settings.exposure=min(0,sc.view_settings.exposure)
    render(sc,root,'top.png',1200 if final else 768,1200 if final else 768,10 if final else 3)
    print('BLENDER_OK',bpy.app.version_string,flush=True)
if __name__=='__main__':main(Path(sys.argv[1]).resolve(),sys.argv[2])
