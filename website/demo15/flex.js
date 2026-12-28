import * as T from 'three'

// Playback reconstructs measured surface displacement in the original
// Blender part's local frame. Live manipulation instead uses a lightweight
// damped elastic lattice. MuJoCo supplies rigid contact and carrier motion.
const vec = () => new T.Vector3()
function update(g) {
  const shape = g.shape
  shape.attributes.position.needsUpdate = true
  shape.computeVertexNormals()
  shape.computeBoundingSphere()
  if (shape.boundingBox) shape.computeBoundingBox()
}
function restore(g) {
  if (!g.base) return
  const {position,normal} = g.shape.attributes
  position.array.set(g.base)
  normal.array.set(g.normals)
  position.needsUpdate = normal.needsUpdate = true
  g.shape.computeBoundingSphere()
  if (g.shape.boundingBox) g.shape.computeBoundingBox()
}
function lattice(skin) {
  const {pieces, body, mat} = skin
  const bounds = new T.Box3()
  for (const g of pieces) {
    g.shape.computeBoundingBox()
    bounds.union(g.shape.boundingBox)
  }
  const size=bounds.getSize(vec()).toArray()
  const origin=bounds.min.toArray()
  const rug=mat.role==='area_rug'
  const cloth=mat.type==='surface'||rug
  const cell=cloth ? .078 : .052
  const [nx,ny,nz]=size.map(x=>Math.max(3,Math.min(38,Math.ceil(x/cell)+1)))
  const stride=nx*ny, count=stride*nz
  const spacing=size.map((v,i)=>v/([nx,ny,nz][i]-1))
  const displacement=new Float32Array(count*3),velocity=displacement.slice()
  const external=new Float32Array(count),fixed=new Uint8Array(count)
  const weighted=pieces.some(g=>!!g.mobility)
  const weights=pieces.map((g)=>{
    const fade=g.mobility ? atob(g.mobility) : null
    if (fade && fade.length!==g.v) throw new Error('Invalid attachment weights')
    const ids=new Uint32Array(g.v*8),coeff=new Float32Array(ids.length)
    const strides=[1,nx,stride],dimensions=[nx,ny,nz]
    const ratio=spacing.map(v=>1/Math.max(v,1.e-8))
    for(let v=0;v<g.v;v++){
      let base=0
      const f=[0,0,0]
      for(let j=0;j<3;j++){
        const s=Math.max(0,(g.base[v*3+j]-origin[j])*ratio[j])
        const k=Math.min(dimensions[j]-2,Math.floor(s))
        base+=k*strides[j]
        f[j]=Math.min(1,s-k)
      }
      const mobility=fade ? fade.charCodeAt(v)/255 : 1
      for(let j=0;j<8;j++){
        ids[v*8+j]=3*(base+(j&1)+(j&2?nx:0)+(j&4?stride:0))
        coeff[v*8+j]=mobility*(j&1?f[0]:1-f[0])*(j&2?f[1]:1-f[1])*(j&4?f[2]:1-f[2])
      }
    }
    return {g,ids,coeff}
  })
  const edges=[]
  const nodes=[]
  for(let k=0;k<nz;k++)for(let j=0;j<ny;j++)for(let i=0;i<nx;i++){
    const h=i+nx*j+stride*k
    if(i)edges.push((h-1)*3,h*3)
    if(j)edges.push((h-nx)*3,h*3)
    if(k)edges.push((h-stride)*3,h*3)
    // Older packages lack the per-vertex weights from the original pinned nodes.
    if(!weighted && mat.carrier && (cloth?k===nz-1:k===0))fixed[h]=1
    nodes.push(new T.Vector3(origin[0]+i*spacing[0],origin[1]+j*spacing[1],origin[2]+k*spacing[2]))
  }
  const links=new Uint32Array(edges)
  // A bounded, semi-implicit approximation for interactive dragging only.
  const frequency=cloth?13:Math.min(39,Math.max(18,Math.sqrt(mat.youngsModulus_Pa/Math.max(1,mat.density))*.58))
  const coupling=cloth?31:24,decay=1.16*frequency
  const back=frequency*frequency
  const press=vec(),pull=vec(),axis=vec(),inverse=new T.Quaternion()
  const center=vec(),start=vec(),movement=vec()
  let held=false,life=0
  function grab(point,normal){
    held=true
    life=1.7
    start.copy(point)
    center.copy(point).sub(body.node.position).applyQuaternion(inverse.copy(body.node.quaternion).invert())
    axis.copy(normal).normalize()
    const reach=rug ? .156 : cloth ? .092 : Math.max(.049,Math.min(.118,Math.max(...size)*.208))
    for(let i=0;i<count;i++)external[i]=Math.exp(-nodes[i].distanceToSquared(center)/(2*reach*reach))
  }
  function release(){ held=false;life=1.5 }
  function solve(delta,handle){
    if(!held && life<=0)return false
    const dt=Math.min(.04,Math.max(.0001,delta))
    const iterations=Math.max(1,Math.ceil(dt*120)),h=dt/iterations
    if(!held)life-=dt
    if(!held && life<=0){
      displacement.fill(0);velocity.fill(0);pieces.forEach(restore);return true
    }
    press.set(0,0,0)
    if(held){
      const limit=rug ? .063 : cloth ? .068 : mat.role==='arm_pad' ? .015 : .037
      press.copy(axis).multiplyScalar(cloth?-.014:-.026)
      if(handle && handle.b===body){
        pull.copy(handle.goal).sub(handle.point).applyQuaternion(inverse.copy(body.node.quaternion).invert())
        press.addScaledVector(pull,.85)
      }else {
        movement.copy(start).sub(body.node.position).applyQuaternion(inverse.copy(body.node.quaternion).invert())
        press.addScaledVector(movement.sub(center),.49)
      }
      if(rug) {
        press.x*=.42
        press.y*=.42
        press.z=Math.max(-.0025,press.z)
      }
      press.clampLength(0,limit)
    }
    const goal=press.toArray()
    for(let r=0;r<iterations;r++){
      for(let i=0;i<links.length;i+=2){
        const a=links[i],b=links[i+1]
        for(let j=0;j<3;j++){
          const p=(displacement[b+j]-displacement[a+j])*h*coupling*coupling
          velocity[a+j]+=p
          velocity[b+j]-=p
        }
      }
      for(let v=0;v<count;v++)for(let c=0;c<3;c++){
        const k=3*v+c
        if(fixed[v]){velocity[k]=0;continue}
        velocity[k]+=h*(back*(goal[c]*external[v]-displacement[k])-decay*velocity[k])
        displacement[k]+=h*velocity[k]
      }
    }
    for(const {g,ids,coeff} of weights){
      const out=g.shape.attributes.position.array
      out.set(g.base)
      for(let i=0,k=0;i<ids.length;i+=8,k+=3){
        for(let n=i;n<i+8;n++){
          const j=ids[n],f=coeff[n]
          out[k]+=displacement[j]*f
          out[k+1]+=displacement[j+1]*f
          out[k+2]+=displacement[j+2]*f
        }
        if(rug) out[k+2]=Math.max(origin[2],out[k+2])
      }
      update(g)
    }
    return true
  }
  return {grab,release,solve}
}
export function elasticSurfaces(pack,scene) {
  const actors = new Map()
  const pieces = pack.geometry.filter(g=>g.flex)
  for (const g of pieces) {
    const attrs=g.shape.attributes
    g.base=attrs.position.array.slice()
    g.normals=attrs.normal.array.slice()
    attrs.position.setUsage(T.DynamicDrawUsage)
    attrs.normal.setUsage(T.DynamicDrawUsage)
    if (!actors.has(g.flex)) actors.set(g.flex,{mat:pack.flex[g.flex],pieces:[],body:pack.bodies[g.b]})
    actors.get(g.flex).pieces.push(g)
  }
  let active=null,inside=false
  const clip=pack.actions.find(v=>v.name==='Press')
  const tool=clip?new T.Mesh(new T.SphereGeometry(clip.radius,48,28),new T.MeshStandardMaterial({
    color:0x33617a,roughness:.22,metalness:.23,
  })):null
  if(tool){
    tool.castShadow=true;tool.visible=false
    scene.add(tool)
  }
  const goal=vec()
  function reset() {
    if(tool)tool.visible=false
    if(inside)pieces.forEach(restore)
    else if(active) for(const g of pieces) if(!pack.bodies[g.b].fabric)restore(g)
    inside=false;active=null
  }
  function pose(a,b,f,name='Press') {
    if(!tool)return
    inside=true;tool.visible=name==='Press'
    if(tool.visible)tool.position.fromArray(clip.probe[a]).lerp(goal.fromArray(clip.probe[b]),f)
    for(const g of pieces){
      const data=tool.visible?g:g.variants?.[name]
      if(!data?.k)continue
      const v=g.shape.attributes.position.array, n=v.length
      v.set(g.base)
      let start=0
      for(let j=0;j<data.k;j++,start+=n){
        const w=data.weights[a*data.k+j]*(1-f)+data.weights[b*data.k+j]*f
        for(let k=0;k<n;k++)v[k]+=data.displacements[start+k]*w
      }
      update(g)
    }
  }
  // One local displacement per unique surface vertex. The rigid track has
  // already moved the rail at this same instant in the Isaac Sim recording.
  function guidePose(id,a,b,f) {
    if (!inside) {
      pose(0,0,0)
      if (tool) tool.visible=false
    }
    for (const g of pieces) {
      if (g.guide?.guide!==id) continue
      const {unit,count,samples,indices}=g.guide
      const out=g.shape.attributes.position.array
      const ca=(1-f)*unit, cb=f*unit
      const ia=a*count*3, ib=b*count*3
      for(let i=0;i<g.v;i++) {
        const k=indices[i]*3
        for(let j=0;j<3;j++) {
          out[i*3+j]=g.base[i*3+j]+samples[ia+k+j]*ca+samples[ib+k+j]*cb
        }
      }
      update(g)
    }
  }
  function pick(g,pt,normal) {
    if(!g?.flex)return
    reset()
    active=lattice(actors.get(g.flex))
    active.grab(pt,normal)
  }
  return {reset,pose,guidePose,pick,release:()=>active?.release(),
    step(dt,grab) {
      if(!active)return false
      if(!active.solve(dt,grab)){active=null;return false}
      return true
    },
    dispose(){if(tool){scene.remove(tool);tool.geometry.dispose();tool.material.dispose()}}
  }
}
