import * as T from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { unpackRoom } from './package.js'
import { makeSimulation, loadEngine } from './dynamics.js'
import { elasticSurfaces } from './flex.js'
import { loadPattern, fabricSystem } from './cloth.js'
import { clothControl } from './handle.js'
import { addLights, materialFor } from './lighting.js'

const V = (...coords) => new T.Vector3(...coords)
const clamp = (v, a, b) => Math.max(a, Math.min(v, b))
const safe = (fn) => {
  try {
    fn()
  } catch (e) {
    console.warn(e)
  }
}

export async function openRoom(host, url, room, signal, callbacks) {
  const { progress, onPart, onHover, onSample, onMode, onLost } = callbacks
  const dispose = []
  function clean() {
    while (dispose.length) safe(dispose.pop())
  }
  signal.addEventListener('abort', clean, { once: true })
  const own = (f) => dispose.push(f)
  try {
    const [pack, mj, pattern] = await Promise.all([
      unpackRoom(url, signal, progress).then((p) => {
        own(p.dispose)
        return p
      }),
      loadEngine(),
      loadPattern(room.id),
    ])
    signal.throwIfAborted()
    if (room.id !== pack.id) throw new Error('Selected room and physics stage do not match.')
    const renderer = new T.WebGLRenderer({
      antialias: true,
      alpha: false,
      powerPreference: 'high-performance',
    })
    const canvas = renderer.domElement
    own(() => {
      renderer.dispose()
      renderer.forceContextLoss()
      canvas.remove()
    })
    canvas.setAttribute('aria-label', room.title + ' interactive scene')
    canvas.tabIndex = 0
    canvas.style.touchAction = 'none'
    host.append(canvas)
    function listen(obj, name, fn, settings) {
      obj.addEventListener(name, fn, settings)
      own(() => obj.removeEventListener(name, fn, settings))
    }
    listen(canvas, 'webglcontextlost', (e) => {
      e.preventDefault()
      if (!signal.aborted) onLost()
    })
    const scene = new T.Scene()
    const C = pack.camera
    const camera = new T.PerspectiveCamera(
      (2 * Math.atan((0.5 * C.h) / C.f) * 180) / Math.PI,
      C.w / C.h,
      0.012,
      130,
    )
    camera.up.set(0, 0, 1)
    const controls = new OrbitControls(camera, canvas)
    own(() => controls.dispose())
    controls.enableDamping = false
    controls.zoomToCursor = true
    controls.minDistance = 0.139
    controls.maxDistance = Math.max(14, -C.p[1] * 1.96)
    controls.minPolarAngle = 0.007
    controls.maxPolarAngle = Math.PI * 0.611
    const mcache = new Map()
    for (const [key, s] of Object.entries(pack.materials)) mcache.set(key, materialFor(pack, key))
    own(() => {
      for (const mat of mcache.values()) mat.dispose()
    })
    own(addLights(scene, pack, renderer))
    const bodies = pack.bodies
    const obstacles = [],
      planes = []
    for (const b of bodies) {
      const group = (b.node = new T.Group())
      group.name = b.name
      group.position.fromArray(b.p)
      scene.add(group)
    }
    for (const g of pack.geometry) {
      const b = bodies[g.b]
      const mesh = new T.Mesh(g.shape, mcache.get(g.m))
      mesh.name = b.name
      mesh.userData.body = b
      mesh.userData.batch = g
      mesh.receiveShadow = g.c !== 6
      mesh.castShadow = !!g.s
      if (!pack.lights.some((x) => x.style === 'SUN') && g.c) mesh.castShadow = false
      b.node.add(mesh)
      // The visible glass of a moving pane or a lid can be grabbed too.
      // Transparent background scenery stays outside the pointer targets.
      const movingPane = b.joint && g.m.startsWith('glass:')
      if (g.c !== 6 && (g.flex || movingPane || mesh.material.opacity > 0.21)) obstacles.push(mesh)
      if (g.c) planes.push([mesh, g.c])
    }
    const elastic = elasticSurfaces(pack, scene)
    own(elastic.dispose)
    const drape = clothControl(fabricSystem(pack, pattern))
    const mark = drape && document.createElement('span')
    const pin = V()
    if (mark) {
      mark.setAttribute('aria-hidden','true')
      mark.className='d15-grasp'
      mark.hidden=true
      mark.style.cssText='pointer-events:none;position:absolute;width:13px;height:13px;transform:translate(-50%,-50%);border-radius:50%;border:2px solid white;box-shadow:0 0 0 1px #10203b80,0 1px 5px #08173170;background:#204dff66'
      host.append(mark)
      own(()=>mark.remove())
    }
    function gripMarker(){
      if(!mark)return
      if(mode!=='live'||!drape.locate(pin)){mark.hidden=true;return}
      pin.project(camera)
      mark.hidden=Math.abs(pin.x)>1||Math.abs(pin.y)>1||Math.abs(pin.z)>1
      if(!mark.hidden){
        mark.style.left=(50+pin.x*50)+'%'
        mark.style.top=(50-pin.y*50)+'%'
      }
    }
    const sim = makeSimulation(mj, pack)
    own(() => sim.destroy())
    sim.sync()
    drape?.sync()
    const byName = sim.byName
    let mode = 'live',
      selected = byName.get(pattern?.[0].name ?? room.select),
      selectedFabric = selected?.fabric ?? null,
      hover = null,
      hoveredFabric = null,
      clip = null,
      play = false,
      time = 0,
      speed = 1
    let dragging = null,
      dirty = true,
      visible = true,
      last = 0,
      lastReport = 0,
      tickId = 0
    const [xmin, xmax, ymin, ymax, height] = pack.bounds
    const target0 = V((xmin + xmax) * 0.5, (ymin + ymax) * 0.5, 0.932)
    const dir = V(),
      look = V(),
      size = V()
    let pose = 'camera'
    const colored = new Map()
    const actionMap = new Map(pack.actions.map((a) => [a.name, a]))
    const bounds = new T.Box3()
    const ndc = new T.Vector2()
    const ray = new T.Raycaster()
    const plane = new T.Plane()
    const inter = V(),
      end = V(),
      axis = V(),
      arm = V()
    const qa = new T.Quaternion(),
      qb = new T.Quaternion()
    let pointer = null
    const segments = new T.BufferGeometry()
    segments.setAttribute('position', new T.BufferAttribute(new Float32Array(6), 3))
    const tether = new T.Line(
      segments,
      new T.LineBasicMaterial({ color: 0x204dff, depthTest: false, transparent: true, opacity: 0.86 }),
    )
    tether.frustumCulled = false
    tether.visible = false
    tether.renderOrder = 99
    scene.add(tether)
    own(() => {
      segments.dispose()
      tether.material.dispose()
    })
    function paint() {
      for (const [mesh, original] of colored) {
        mesh.material.dispose()
        mesh.material = original
      }
      colored.clear()
      const color = (b, intensity, fabric) => {
        if (!b) return
        if (b.fabric) return
        for (const child of b.node.children) {
          if (fabric && child.userData.batch?.flex !== fabric) continue
          const src = child.material
          if ((!b.joint && src.opacity < 0.1) || src.name.startsWith('light:')) continue
          colored.set(child, src)
          const m = src.clone()
          if (b.joint && m.opacity < 0.1) m.opacity = 0.115
          m.onBeforeCompile = src.onBeforeCompile
          m.emissive.r += intensity * 0.021
          m.emissive.g += intensity * 0.166
          m.emissive.b += intensity * 0.479
          m.emissiveIntensity = Math.max(m.emissiveIntensity, 1)
          child.material = m
        }
      }
      if (mode === 'live') {
        if (!hoveredFabric || selected !== hover) color(selected, 0.193, selectedFabric)
        if (hover && (hover !== selected || hoveredFabric)) color(hover, hoveredFabric ? .19 : .45, hoveredFabric)
      }
      dirty = true
    }
    own(() => {
      for (const [child, src] of colored) {
        child.material.dispose()
        child.material = src
      }
    })
    function clearHover() {
      if (hover) {
        hover = hoveredFabric = null
        paint()
        onHover(null)
      }
    }
    function choose(name, focus = false) {
      const b = byName.get(name)
      if (!b || !b.kg) return
      if (drape?.inHand && drape.inHand !== name) drape.release()
      selectedFabric = b.fabric ?? null
      selected = b.joint?.coupled ? byName.get('Jib') : b
      onPart(selected)
      paint()
      if (focus) frame(selected)
      stats()
    }
    function inspect(name) {
      if (byName.get(name)?.fabric) { choose(name, true); return }
      const g = pack.geometry.find(g => g.flex && g.flex === name)
      if (!g) {
        choose(name, true)
        return
      }
      selected = bodies[g.b]
      selectedFabric = name
      onPart({ ...selected, focusKey: name, role: pack.flex[name]?.role })
      paint()
      frame(selected)
      stats()
    }
    function cutaway(p) {
      const top = pose === 'plan' || p.z > height + 0.005
      return [
        false,
        p.x < xmin + 0.009,
        p.x > xmax - 0.009,
        p.y < ymin + 0.044,
        p.y > ymax - 0.04,
        top,
        top || p.x < xmin || p.x > xmax || p.y > ymax,
      ]
    }
    function openings() {
      const cut = cutaway(camera.position)
      for (const [mesh, k] of planes) mesh.visible = !cut[k]
    }
    function updateView() {
      openings()
      dirty = true
    }
    controls.addEventListener('change', updateView)
    controls.addEventListener('start', () => {
      pose = 'custom'
      clearHover()
    })
    function renderSize() {
      const r = host.getBoundingClientRect()
      if (!r.width || !r.height) return
      renderer.setPixelRatio(Math.min(devicePixelRatio || 1, 1.78, 1550 / r.width))
      renderer.setSize(Math.round(r.width), Math.round(r.height), false)
      camera.aspect = r.width / r.height
      if (pose === 'camera') setLens()
      camera.updateProjectionMatrix()
      dirty = true
    }
    const resize = new ResizeObserver(renderSize)
    resize.observe(host)
    own(() => resize.disconnect())
    const visibility = new IntersectionObserver((entries) => {
      visible = entries[0].isIntersecting
      last = 0
      dirty = true
    })
    visibility.observe(host)
    own(() => visibility.disconnect())
    function setLens() {
      camera.fov = (2 * Math.atan((0.5 * C.h) / C.f) * 180) / Math.PI
      camera.setViewOffset(C.w, C.h, C.w / 2 - C.cx, C.h / 2 - C.cy, C.w, C.h)
    }
    function detailAngle(b, dist, wall) {
      const label = b.name
      const small = size.length() < .43
      if (wall >= 1 && wall <= 4 && b.joint) {
        // Face the window from inside the room, even if the input camera
        // is outside the wall or nearly parallel to it.
        const side = wall % 2 ? 1 : -1
        if (wall <= 2) dir.set(side, clamp(dir.y, -.43, .43), .059)
        else dir.set(clamp(dir.x, -.31, .31), side, .059)
        if (room.id === 'C1' && label.startsWith('Balcony_sash')) return
      } else if (/^(Ball_|Orange_|Clementine_)/i.test(label)) {
        dir.set(.027, -.176, 1)
      } else if (/_(?:swivel|caster)\d+_(wheel|fork)$/i.test(label)) {
        const cart = byName.get(label.split(/_(?:swivel|caster)/)[0])
        if (cart) {
          dir.copy(look).sub(cart.node.position)
          dir.z = 0
          dir.normalize().z = label.endsWith('_fork') ? -.055 : .061
        }
      } else if (room.id === 'C3' && /^(Edition|Folio)_/.test(label)) {
        if (b.p[0] > 3.9) dir.set(-1, -.007, .018)
        else dir.set(.011, -1, .023)
      } else if (room.id === 'M3' && /^Cue_\d/.test(label)) {
        dir.set(b.p[0] < 0 ? 1 : -1, -.06, .059)
      } else if (room.id === 'H2' && label === 'Tonearm') {
        dir.set(.17, -1, .99)
        return
      } else if (room.id === 'H2' && label === 'Platter') {
        dir.set(.06, -1, .086)
        return
      } else if (room.id === 'H3' && label.startsWith('Chilled_tray')) {
        dir.set(.1, -1, .12)
        return
      } else if (room.id === 'H3' && label === 'Oven_rack') {
        dir.set(-1, -.16, .23)
        return
      } else if (room.id === 'M2' && label.endsWith('_drum')) {
        dir.set(.13, -1, .18)
        return
      } else if (!b.joint && size.z < .28 * Math.max(size.x, size.y)) {
        dir.z = Math.max(.77, dir.z)
      }
      // Only adjust a close-up. Do not hide furniture, alter the input
      // camera, move the object, or open a closed appliance for the user.
      scene.updateMatrixWorld()
      const check = new T.Raycaster()
      check.near = camera.near
      check.far = dist + .52 * size.length()
      function visibleFrom(v) {
        const origin = look.clone().addScaledVector(v.normalize(), dist)
        const cut = cutaway(origin)
        check.set(origin, v.clone().negate())
        const first = check.intersectObjects(obstacles, false).find(h => !cut[h.object.userData.batch.c])
        return first?.object.userData.body === b
      }
      if (visibleFrom(dir)) return
      // Upholstery often covers the exact centre of its rigid frame.
      // Keep the room-side view of assembled beds and stacked textiles.
      if (b.node.children.some(mesh => mesh.userData.batch?.flex) ||
          /^(Divan|Oak_bed|Upholstered_frame|Ivory_sofa)$/.test(label)) return
      const h = Math.atan2(dir.y, dir.x)
      for (const [yaw, z] of [[0, .8], [.92, .36], [-.92, .36], [0, 1.95],
          [1.72, .27], [-1.72, .27], [Math.PI, .37], [0, small ? 14 : 3.6]]) {
        const test = V(Math.cos(h+yaw), Math.sin(h+yaw), z)
        if (visibleFrom(test)) {dir.copy(test); return}
      }
    }
    function aimFabric(b, fabric, dist) {
      // A blanket, a second pillow or the frame can occupy the centre
      // of a textile's bounding box. Aim for an exposed patch instead.
      const patches = b.node.children.filter(m => m.userData.batch?.flex === fabric)
      if (!patches.length) return dist
      scene.updateMatrixWorld()
      const role = pack.flex[fabric].role
      const draped = /pillow|cushion|pad|throw|duvet|mattress|deck_foam|sheet|bedspread|coverlet/.test(role)
      const inspect = new T.Raycaster()
      inspect.near = camera.near
      const end = V(), ray = V(), origin = V()
      const eye = [dir.clone()]
      if (draped) {
        if (role === 'mattress' || role === 'deck_foam') eye.push(V(-1, -.23, .025), V(1, -.21, .046), V(.076, -1, .009))
        else eye.push(V(.014, -.14, 1), V(-1, -.45, .36), V(1, -.45, .36))
      }
      for (const v of eye) {
        const range = role === 'mattress' && v !== eye[0] ? Math.min(dist, 2.59) : dist
        origin.copy(look).addScaledVector(v.normalize(), range)
        const cut = cutaway(origin)
        const right = V(-v.y, v.x, 0).normalize()
        const up = V().crossVectors(v, right)
        function point(dx, dy) {
          end.copy(look).addScaledVector(right, dx * range).addScaledVector(up, dy * range)
          inspect.set(origin, ray.copy(end).sub(origin).normalize())
          inspect.far = range * 1.7
          const h = inspect.intersectObjects(patches, false).find(x => !cut[x.object.userData.batch.c])
          if (!h) return
          inspect.far = h.distance + .001
          const visible = inspect.intersectObjects(obstacles, false).find(x => !cut[x.object.userData.batch.c])
          if (visible?.object.userData.batch.flex !== fabric) return
          look.copy(end)
          dir.copy(origin).sub(look)
          return dir.length()
        }
        const center = point(0, 0)
        if (center) return center
        for (const d of [.062,.123,.188,.262,.32]) {
          for (const [x, y] of [[0,1],[-1,0],[1,0],[0,-1],[-.77,.77],[.77,.77],[-.77,-.77],[.77,-.77]]) {
            const hit = point(d*x, d*y)
            if (hit) return hit
          }
        }
      }
      return dist
    }
    function frame(b) {
      clearHover()
      camera.clearViewOffset()
      camera.fov = 48
      pose = 'detail'
      b.node.updateWorldMatrix(true, true)
      const fabric = mode === 'live' && b === selected ? selectedFabric : null
      if (fabric) {
        bounds.makeEmpty()
        for (const m of b.node.children)
          if (m.userData.batch?.flex === fabric) bounds.expandByObject(m)
      } else bounds.setFromObject(b.node)
      if (bounds.isEmpty()) {
        home()
        return
      }
      bounds.getCenter(look)
      bounds.getSize(size)
      let dist = clamp(size.length() * 1.675, 0.405, 4.586)
      dir.copy(camera.position).sub(look).normalize()
      if (Math.abs(dir.z) > 0.851) dir.set(0.32, -1, 0.49)
      if (dir.z < 0.105) dir.z = 0.221
      if (b.name.startsWith('Patio') || b.name.includes('sash')) dir.z = 0.062
      // The drawer origin is the front plate. Its geometry center would
      // put the focal point behind the face or inside the closed cabinet.
      if (fabric && b.fabric && drape) {
        dist = drape.focus(fabric,dir,look)
        if (camera.aspect < 1.07) dist *= clamp(1.05/camera.aspect,1,1.46)
      } else if (fabric && pack.flex[fabric].role === 'area_rug') {
        dir.set(.061, -.724, 1)
        dist = Math.min(.83 * size.length(), 2.13)
      } else if (fabric && pack.flex[fabric].role === 'head_pad') {
        dir.set(.12, -1, .29)
        dist = .99 * size.length()
      } else if (b.joint?.slide && /drawer|tray|ash_pan|cutlery|saucepans/i.test(b.name)) {
        sim.axis(b, dir).multiplyScalar(Math.sign(b.open) || 1)
        const tangent = V(-dir.y, dir.x, 0)
        dir.addScaledVector(tangent, tangent.dot(camera.position.clone().sub(look)) < 0 ? -0.43 : 0.43)
        dir.z = 0.397
        look.copy(b.node.position)
        // Keep the detail camera in front of a chair or other obstruction.
        // Cast from the drawer outward, including the sides of the handle.
        scene.updateMatrixWorld()
        dir.normalize()
        const sight = new T.Raycaster(look.clone(), dir.clone(), 0.018, dist + 0.12)
        const offset = Math.min(0.14, 0.23 * Math.max(size.x, size.y))
        for (const side of [0, 1, -1]) {
          const target = look.clone().addScaledVector(tangent, side * offset)
          sight.set(target, dir)
          const hit = sight.intersectObjects(obstacles, false)
            .find(({ object }) => object.visible && object.userData.body !== b)
          if (hit) dist = Math.min(dist, Math.max(0.37, hit.distance * 0.81))
        }
      } else if (mode === 'live') {
        const wall = b.node.children.find(o => o.userData.batch?.c)?.userData.batch?.c
        if (b.joint && wall >= 1 && wall <= 4) {
          const span = wall <= 2 ? xmax - xmin : ymax - ymin
          dist = Math.min(dist, .736 * span)
        }
        detailAngle(b, dist, wall)
      } else if (room.id === 'C3' && b.name.startsWith('Edition_')) {
        if (b.p[0] > 3.9) dir.set(-1, -0.065, 0.052)
        else dir.set(0.021, -1, 0.054)
      }
      if (fabric) dist = aimFabric(b, fabric, dist)
      controls.target.copy(look)
      camera.position.copy(look).addScaledVector(dir.normalize(), dist)
      controls.update()
      camera.updateProjectionMatrix()
      updateView()
    }
    function home(which = 'camera') {
      pose = which
      camera.clearViewOffset()
      if (which === 'plan') {
        camera.fov = 48
        controls.target.set(target0.x, target0.y, 0.25)
        const z = Math.max(ymax - ymin, (xmax - xmin) / camera.aspect) * 1.295 + 1.543
        camera.position.set(target0.x, target0.y - 0.007, z)
      } else {
        setLens()
        camera.position.fromArray(C.p)
        camera.quaternion.fromArray(C.q)
        camera.getWorldDirection(dir)
        const dist = clamp(target0.clone().sub(camera.position).dot(dir), 0.412, 13)
        controls.target.copy(camera.position).addScaledVector(dir, dist)
      }
      controls.update()
      camera.updateProjectionMatrix()
      updateView()
    }
    // Show access to an inner part only when a door is in the way.
    // Merely browsing or focusing a part never fires its motor.
    const behind = {
      Washer_drum: 'Washer_portal', Dryer_drum: 'Dryer_portal',
      Oven_rack: 'Oven_glass',
      Platter: 'Dust_cover', Vinyl_record: 'Dust_cover', Tonearm: 'Dust_cover',
      Chilled_tray_1: 'Cold_door_1', Chilled_tray_2: 'Cold_door_1',
      Chilled_tray_3: 'Cold_door_2', Chilled_tray_4: 'Cold_door_2', Chilled_tray_5: 'Cold_door_2',
    }
    function closedCover() {
      const door = mode === 'live' && byName.get(behind[selected?.name])
      if (!door?.joint || sim.readValue(door) >= .94 * door.hi) return null
      if (!selected.joint && door.node.position.distanceTo(selected.node.position) > .95) return null
      return door
    }
    function openCover() {
      const door = closedCover()
      if (!door) return
      const required = selected.joint?.requires?.[door.name]
      sim.target(door, required ? required * door.unit : door.hi * .983)
      frame(selected)
    }
    function stats() {
      const q = selected?.joint ? sim.readValue(selected) : 0
      const command = selected?.joint ? sim.command(selected) : 0
      onSample({
        time,
        duration: clip ? (clip.frames - 1) / clip.hz : 0,
        playing: play,
        mode,
        q,
        command,
        cover: closedCover()?.name,
        ...drape?.status(),
        holding: selected ? sim.isDriven(selected) : false,
      })
    }
    function applyTime(t) {
      if (!clip) return
      const lastFrame = clip.frames - 1
      const u = clamp(t * clip.hz, 0, lastFrame)
      const a = Math.floor(u),
        b = Math.min(a + 1, lastFrame),
        f = u - a
      const keys = clip.b,
        n = keys.length,
        values = clip.track
      for (let i = 0; i < n; i++) {
        const offset = (a * n + i) * 7,
          k = (b * n + i) * 7
        const node = bodies[keys[i]].node
        node.position.fromArray(values, offset).lerp(end.fromArray(values, k), f)
        node.quaternion
          .slerpQuaternions(qa.fromArray(values, offset + 3), qb.fromArray(values, k + 3), f)
          .normalize()
      }
      if (clip.name === 'Press' || clip.lift) elastic.pose(a,b,f,clip.name)
      else if (pack.flex) elastic.guidePose(clip.name,a,b,f)
      time = u / clip.hz
      dirty = true
    }
    function action(key, autoplay = true, fit = true) {
      endDrag()
      clearHover()
      elastic.reset()
      drape?.reset()
      mode = 'replay'
      play = autoplay
      clip = actionMap.get(key) ?? pack.actions[0]
      for (const b of bodies)
        if (b.kg) {
          b.node.position.fromArray(b.rest ?? b.p)
          if (b.rest) b.node.quaternion.fromArray(b.rest, 3).normalize()
          else b.node.quaternion.identity()
        }
      applyTime(0)
      if (fit) {
        const main = byName.get(key.replace(/^Push_/, ''))
        home(key === 'Break' ? 'plan' : 'camera')
        const views = {
          Steamer: [
            [0.072, -2.047, 1.594],
            [-0.748, -0.455, 1.234],
          ],
          Wool_throw: [
            [-1.262, -3.63, 1.216],
            [-0.187, -1.998, 0.612],
          ],
          Blue_cushion: [
            [-2.356, -2.158, 1.357],
            [-1.055, -0.524, 0.732],
          ],
          Back_cushion: [
            [-0.392, -4.337, 1.429],
            [1.5, -2.838, 0.66],
          ],
          Seat_cushion: [
            [-0.58, -3.446, 1.449],
            [1.292, -2.39, 0.502],
          ],
          Refrigerator_shelf: [
            [-0.205, -2.792, 1.691],
            [-1.312, -0.847, 1.354],
          ],
          Cold_door_1: [
            [-0.16, -2.741, 1.13],
            [-1.337, -0.82, 0.53],
          ],
          Cold_door_2: [
            [-0.207, -2.614, 1.53],
            [-1.337, -0.819, 1.358],
          ],
          Workcell: [
            [1.286, -4.872, 1.774],
            [-0.119, -2.61, 1.193],
          ],
          Jib: [
            [0.335, -5.09, 1.818],
            [-0.655, -2.033, 1.332],
          ],
          Patio_sash_3: [
            [1.064, -3.151, 1.43],
            [-1.73, -1.739, 1.198],
          ],
          Desk_drawer__1: [
            [-0.536, 1.638, 1.247],
            [0.592, 2.197, 0.649],
          ],
          Desk_drawer_1: [
            [-0.638, 1.109, 1.223],
            [0.552, 1.743, 0.649],
          ],
          Lower_tilt_front: [[0.79, -3.15, 1.616], main?.p],
          Break: [
            [-0.107, -2.312, 4.068],
            [-0.108, -2.256, 0.778],
          ],
        }
        if (clip.view) views[clip.name] = clip.view
        if (views[key]) {
          const [pos, to] = views[key]
          pose = key === 'Break' ? 'plan' : 'detail'
          camera.clearViewOffset()
          camera.fov = clip.view
            ? 2 * Math.atan(18 / (clip.view[2] * camera.aspect)) * 180 / Math.PI : 48
          camera.position.fromArray(pos)
          controls.target.fromArray(to)
          controls.update()
          camera.updateProjectionMatrix()
          updateView()
        } else if (main) frame(main)
      }
      onMode('replay', clip.name)
      paint()
      stats()
    }
    function live() {
      endDrag()
      mode = 'live'
      if (clip?.view) {
        const subject=pack.geometry.find(g=>g.flex===clip.subject)
        if(subject && bodies[subject.b].kg) choose(bodies[subject.b].name)
        // The recorded side view shows the depth of the indentation. Once
        // the probe is gone, turn toward the cloth for a usable touch area.
        if (clip.subject === 'Roman_linen' && room.id === 'C3') {
          camera.position.set(2.595, 3.275, 2.856)
          controls.target.set(2.189, 3.735, 2.805)
          controls.update()
          camera.updateProjectionMatrix()
          updateView()
        }
      }
      elastic.reset()
      play = false
      clip = null
      time = 0
      sim.sync()
      drape?.sync()
      onMode('live')
      paint()
      stats()
    }
    function hit(e) {
      const r = canvas.getBoundingClientRect()
      ndc.set(((e.clientX - r.left) * 2) / r.width - 1, 1 - ((e.clientY - r.top) * 2) / r.height)
      ray.setFromCamera(ndc, camera)
    }
    function pick(e) {
      hit(e)
      scene.updateMatrixWorld()
      const intersections = ray.intersectObjects(obstacles, false)
      for (const result of intersections) {
        if (!result.object.visible) continue
        const b = result.object.userData.body
        const batch = result.object.userData.batch
        if (!b.kg && !batch?.flex) return null
        const normal = result.face?.normal.clone()
        if (normal && normal.clone().transformDirection(result.object.matrixWorld).dot(ray.ray.direction)>0) normal.negate()
        return { b, point: result.point, batch, normal }
      }
      return null
    }

    function endDrag(e) {
      if (!dragging || (e && e.pointerId !== pointer)) return
      if (canvas.hasPointerCapture(pointer)) canvas.releasePointerCapture(pointer)
      if (dragging.drape) drape.release()
      else {
        sim.end()
        elastic.release()
      }
      delete canvas.dataset.fabric
      controls.enabled = true
      canvas.style.cursor = 'grab'
      pointer = null
      dragging = null
      tether.visible = false
      dirty = true
    }
    function down(e) {
      if (mode !== 'live' || e.button !== 0 || e.ctrlKey || e.metaKey || pointer !== null) return
      const choice = pick(e)
      if (!choice) return
      e.preventDefault()
      e.stopImmediatePropagation()
      pointer = e.pointerId
      canvas.setPointerCapture(pointer)
      canvas.focus({ preventScroll: true })
      controls.enabled = false
      canvas.style.cursor = 'grabbing'
      const { b, point } = choice
      if (drape?.inHand) drape.release()
      if (b.kg) choose(b.name)
      if (b.fabric && drape) {
        drape.grab(b.fabric,point)
        canvas.dataset.fabric=b.fabric
        hover=b
        hoveredFabric=b.fabric
        onHover({name:b.name, role:pack.flex[b.fabric].role})
        const eye=camera.getWorldDirection(V())
        const floor=e.shiftKey && Math.abs(eye.z)>.06
        const metres=2*point.distanceTo(camera.position)*Math.tan(camera.fov*Math.PI/360)/canvas.clientHeight
        dragging={ b, drape:true, point:point.clone(), y:e.clientY, eye, floor, metres }
        plane.setFromNormalAndCoplanarPoint(floor ? V(0,0,1) : eye,point)
        paint()
        return
      }
      const body = b.kg ? selected : b
      const fabric = choice.batch?.flex && pack.flex[choice.batch.flex]
      const local = fabric && (!body.kg || (!e.shiftKey && (fabric.carrier || fabric.role === 'area_rug')))
      if (fabric && choice.normal && (local || !fabric.carrier)) {
        elastic.pick(choice.batch, point, choice.normal)
        canvas.dataset.fabric = choice.batch.flex
        hoveredFabric = choice.batch.flex
        hover = b
        onHover({name:b.name, role:fabric.role})
      }
      const anchor = point.clone().project(camera)
      dragging = { b: body, x: e.clientX, y: e.clientY }
      if (local) {
        // Do not apply a whole-body force to a chair when pressing its upholstery.
        dragging.local = { b, point: point.clone(), goal: point.clone() }
        plane.setFromNormalAndCoplanarPoint(camera.getWorldDirection(dir), point)
      } else if (body.joint) {
        const ax = sim.axis(body, axis)
        if (!body.joint.slide) {
          arm.copy(point).sub(body.node.position)
          ax.cross(arm)
        }
        const off = point.clone().addScaledVector(ax, 0.01).project(camera).sub(anchor)
        const dx = off.x * canvas.clientWidth * 50,
          dy = -off.y * canvas.clientHeight * 50
        const len = Math.hypot(dx, dy)
        const threshold = body.joint.slide ? 97 : 56
        const sign = body.open >= 0 ? 1 : -1
        Object.assign(dragging, {
          q0: sim.readValue(body),
          dx: len > threshold ? dx / len : 0,
          dy: len > threshold ? dy / len : sign,
          scale: len > threshold ? len : body.joint.slide ? 356 : 118,
        })
      } else {
        const horizontal =
          e.shiftKey || body.kg > 10 || body.name === 'Cue_ball' || body.name.startsWith('Ball_')
        plane.setFromNormalAndCoplanarPoint(horizontal ? V(0, 0, 1) : camera.getWorldDirection(dir), point)
        sim.begin(body, point, horizontal ? 'floor' : 'vertical')
      }
      paint()
    }
    function move(e) {
      if (dragging) {
        if (e.pointerId !== pointer) return
        e.preventDefault()
        e.stopImmediatePropagation()
        if (dragging.drape) {
          hit(e)
          if (ray.ray.intersectPlane(plane, inter))
            drape.move(inter.sub(dragging.point),dragging.floor,dragging.eye,(dragging.y-e.clientY)*dragging.metres)
        } else if (dragging.local) {
          hit(e)
          if (ray.ray.intersectPlane(plane, inter)) dragging.local.goal.copy(inter)
        } else if (dragging.b.joint) {
          const { b, x, y, dx, dy, scale, q0 } = dragging
          sim.target(b, q0 + ((e.clientX - x) * dx + (e.clientY - y) * dy) / scale)
        } else if (sim.grab) {
          hit(e)
          if (ray.ray.intersectPlane(plane, inter)) {
            inter.x = clamp(inter.x, xmin + 0.035, xmax - 0.035)
            inter.y = clamp(inter.y, ymin - 0.87, ymax - 0.026)
            inter.z = clamp(inter.z, 0.012, height - 0.025)
            sim.grab.goal.copy(inter)
          }
        }
        return
      }
      if (mode !== 'live' || e.pointerType === 'touch' || e.buttons) return
      const choice = pick(e)
      const part = choice?.b ?? null, surface=choice?.batch?.flex ?? null
      if (part !== hover || surface !== hoveredFabric) {
        hover = part
        hoveredFabric = surface
        canvas.style.cursor = part ? 'pointer' : 'grab'
        paint()
        onHover(surface ? {name:part.name,role:pack.flex[surface].role} : part)
      }
    }
    listen(canvas, 'pointerdown', down, { capture: true })
    listen(canvas, 'pointermove', move, { capture: true })
    for (const event of ['pointerup', 'pointercancel', 'lostpointercapture'])
      listen(canvas, event, endDrag, { capture: true })
    listen(canvas, 'pointerleave', clearHover)
    listen(window, 'blur', () => { if (dragging) endDrag() })
    listen(canvas, 'dblclick', (e) => {
      if (mode === 'live') {
        const b = pick(e)?.b
        if (b) choose(b.name, true)
        else home()
      } else home()
    })
    function reset() {
      endDrag()
      drape?.reset()
      sim.reset()
      sim.sync()
      live()
      home()
    }
    function nudge() {
      if (!selected?.kg || selected.joint) return
      if (selected.fabric && drape) {
        if (dragging) endDrag()
        if (!drape.inHand && pose === 'camera') frame(selected)
        drape.toggle(selected.name)
        dirty = true
        stats()
        return
      }
      if (selected.name === 'Cue_ball') {
        sim.kick(selected, V(-0.00319, 1, 0), true)
      } else {
        camera.getWorldDirection(dir)
        if (selected.mass > 10) {
          dir.z = 0
          dir.normalize().multiplyScalar(1.37)
        } else dir.z = 0.97
        sim.kick(selected, dir)
      }
    }
    function toggle() {
      if (mode === 'replay') {
        if (time >= (clip.frames - 1) / clip.hz - 0.001) applyTime(0)
        play = !play
        stats()
        return
      }
      if (selected?.joint) {
        const value = sim.readValue(selected)
        sim.target(selected, Math.abs(value) > 0.31 * Math.abs(selected.open) ? 0 : selected.open)
      } else nudge()
    }
    listen(canvas, 'keydown', (e) => {
      if (e.code === 'Space') {
        e.preventDefault()
        if (!e.repeat) toggle()
      }
      if (e.key === 'r' || e.key === 'R') reset()
      if (e.key === 'f' || e.key === 'F') frame(selected)
      if (e.key === '1') home()
      if (e.key === '2') home('plan')
    })
    function draw(t) {
      if (signal.aborted) return
      tickId = requestAnimationFrame(draw)
      if (!visible || document.hidden) {
        last = 0
        return
      }
      const delta = last ? Math.min(0.151, (t - last) / 1000) : 0
      last = t
      if (mode === 'live') {
        if (sim.tick(t)) {
          sim.sync()
          drape?.sync()
          dirty = true
        }
        if (elastic.step(delta, dragging?.local ?? sim.grab)) dirty = true
        if (drape?.update(delta)) dirty = true
        if (sim.grab) {
          const p = segments.getAttribute('position')
          sim.grab.point.toArray(p.array, 0)
          sim.grab.goal.toArray(p.array, 3)
          p.needsUpdate = true
          tether.visible = true
        }
      } else if (play) {
        applyTime(time + delta * speed)
        if (time >= (clip.frames - 1) / clip.hz - 0.0001) {
          play = false
          stats()
        }
      }
      if (dirty) {
        if (t - lastReport > 57) {
          lastReport = t
          stats()
        }
        renderer.render(scene, camera)
        gripMarker()
        dirty = false
      }
    }
    renderSize()
    home()
    progress(0.95)
    signal.throwIfAborted()
    paint()
    renderer.render(scene, camera)
    signal.throwIfAborted()
    progress(1)
    onPart(selected)
    stats()
    own(() => cancelAnimationFrame(tickId))
    tickId = requestAnimationFrame(draw)
    return {
      actions: pack.actions.map((a) => a.name),
      parts: bodies.filter((b) => b.kg && !b.joint?.coupled),
      home,
      reset,
      choose,
      inspect,
      openCover,
      frame: () => frame(selected),
      toggle,
      nudge,
      target: (value) => {
        sim.target(selected, value)
        stats()
      },
      release: () => {
        sim.release(selected)
        stats()
      },
      live,
      action,
      seek: (t) => {
        play = false
        applyTime(t)
        stats()
      },
      speed: (v) => {
        speed = v
      },
      destroy: clean,
    }
  } catch (e) {
    clean()
    throw e
  }
}
