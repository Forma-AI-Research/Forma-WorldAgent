import * as T from 'three'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import { avoidOverlap } from './inspectionPins.js'
import { unpackRoom } from './demo15/package.js'
import { addLights, materialFor } from './demo15/lighting.js'
import rooms from './demo15/rooms.json'

const vec = (...args) => new T.Vector3(...args)
const up = vec(0, 0, 1)
const rad = T.MathUtils.degToRad
// Framing in stage coordinates. Geometry, pivots and travel come from Worlds.
const views = {
  E2: { center: [-1.17, -2.42, 1.29], eye: [-4, -8, 5.7], span: 8.48, floor: [-1.8, -3.15, 0] },
  M2: {
    center: [0.12, -1.61, 1.3],
    eye: [0, -6, 3.25],
    span: 6.35,
    perspective: true,
    floor: [0.71, -2.79, 0],
  },
  C2: { center: [1.14, 1.1, 1.49], eye: [-3.7, -9, 5.1], span: 8.04, floor: [0.36, -0.68, 0] },
}
// Fixed assemblies demonstrate a mounted part. Loose pieces have a reversible
// inspection gesture, separate from the force-driven simulation in Worlds.
const associated = {
  Sofa: 'Cushion2',
  Tea_table: 'Tea_drawer_L',
  Round_end: 'Journal_two',
  Washer: 'Washer_portal',
  Dryer: 'Dryer_portal',
  Sink: 'Vanity_L',
  Fireplace: 'Stove_door',
  Stove: 'Stove_door',
  Storage_cube: 'Cube_lid',
  Bay_window: 'Drapery__1',
}
const gestures = {
  nest: ['Turn', 25],
  cushions: ['Lift', 0.28],
  throw: ['Lift', 0.22],
  books: ['Lift', 0.18],
  steamer: ['Lift', 0.24],
  tables: ['Turn', 28],
  palm: ['Turn', 35],
  seating: ['Turn', 22],
  mantel: ['Lift', 0.14],
}
function motionFor(b, group) {
  const j = b.joint
  if (j)
    return {
      kind: j.slide ? 'Slide' : 'Rotation',
      amount: j.hi || j.lo,
      axis: vec(...j.axis).normalize(),
    }
  if (!b.kg || associated[b.name]) return null
  const [kind, amount] = gestures[group] ?? ['Turn', 25]
  return { kind, amount, axis: up }
}

export async function createInspection(host, id, { groups }, callbacks, signal) {
  const room = views[id],
    center = vec(...room.center)
  const info = rooms.find((r) => r.id === id)
  const pack = await unpackRoom('./inspector/' + id + '-room.d15', signal, () => {})
  signal.addEventListener('abort', pack.dispose, { once: true })
  signal.throwIfAborted()
  if (pack.id !== id) throw new Error('Unexpected inspection room')
  const renderer = new T.WebGLRenderer({ alpha: true, antialias: true })
  const canvas = renderer.domElement
  canvas.setAttribute('aria-label', info.title + ' interactive scene')
  host.append(canvas)
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
  const scene = new T.Scene()
  const camera = room.perspective
    ? new T.PerspectiveCamera(40, 1, 0.025, 45)
    : new T.OrthographicCamera(-1, 1, 1, -1, 0.1, 45)
  camera.up.copy(up)
  camera.position.copy(center).add(vec(...room.eye))
  const controls = new OrbitControls(camera, canvas)
  controls.target.copy(center)
  controls.minPolarAngle = 0.12
  controls.maxPolarAngle = 1.53
  controls.minDistance = 1.2
  controls.maxDistance = 12
  controls.minZoom = 0.72
  controls.maxZoom = 3.5
  controls.zoomToCursor = true
  controls.update()
  controls.saveState()
  const releaseLights = addLights(scene, pack, renderer)
  scene.background = null
  renderer.shadowMap.autoUpdate = false
  const fill = new T.HemisphereLight(0xfffbf4, 0xe8f0ff, 0.62)
  fill.position.copy(up)
  scene.add(fill)
  let raf = 0,
    dirty = true,
    active = null,
    focus = null,
    hover = null
  const meshes = [],
    planes = [],
    parts = {},
    tracks = new Map()
  function draw() {
    if (!raf && !signal.aborted) raf = requestAnimationFrame(frame)
  }
  for (const [group, names] of Object.entries(groups)) {
    for (const name of names) {
      const b = pack.bodies.find((body) => body.name === name)
      const node = new T.Group()
      node.name = name
      scene.add(node)
      parts[name] = {
        name,
        group,
        node,
        progress: 0,
        pos: vec(...b.p),
        parent: b.joint?.parent,
        motion: motionFor(b, group),
      }
    }
  }
  // The outer shell includes scenery beyond the windows and an adjoining
  // corridor. Trim them at the wall returns in this cutaway view only.
  const [xmin, xmax, ymin, ymax, height] = pack.bounds
  renderer.localClippingEnabled = true
  const shellCuts = [
    new T.Plane(vec(1, 0, 0), -xmin + 0.125),
    new T.Plane(vec(-1, 0, 0), xmax + 0.125),
    new T.Plane(vec(0, -1, 0), ymax + 0.125),
  ]
  for (const g of pack.geometry) {
    if (g.c === 5 || g.c === 6) continue
    const b = pack.bodies[g.b]
    if (b.name === 'Bay_window' && g.l[0] > xmax + 1) continue
    if (
      b.name === 'Architecture' &&
      (g.l[0] > xmax + 0.1 || (g.l[1] <= ymin + 0.01 && g.l[2] > height - 0.06))
    )
      continue
    const material = materialFor(pack, g.m)
    if (b.name === 'Architecture') material.clippingPlanes = shellCuts
    const mesh = new T.Mesh(g.shape, material)
    mesh.userData.baseGlow = material.emissive.clone()
    mesh.receiveShadow = true
    mesh.castShadow = !!g.s && !g.c
    if (g.c) planes.push([mesh, g.c])
    parts[b.name].node.add(mesh)
    // The transparent pane belongs to its hinged door or sliding sash.
    if (b.name !== 'Architecture' && (b.joint || material.opacity > 0.14)) meshes.push(mesh)
  }
  for (const part of Object.values(parts)) {
    const box = new T.Box3().setFromObject(part.node)
    const a = (part.anchor = box.getCenter(vec()))
    if (['table', 'side', 'cube', 'nest', 'tables', 'sink'].includes(part.group)) a.z = box.max.z - 0.02
    if (part.name === 'Sofa') a.set(0, -0.26, 0.32)
    if (part.name === 'Stove') a.z = 0.86
    if (part.name === 'Fireplace') a.set(-0.6, 0, 1)
    if (part.name === 'Washer' || part.name === 'Dryer') a.set(0, 0, 1.16)
    if (part.name === 'Bay_window') a.set(3.65, 1, 1.38)
    if (part.name === 'Laundry_door') a.x -= 0.04
    if (part.group === 'drawers') a.x = box.max.x
    if (part.group === 'left' || part.group === 'right' || part.group === 'pan') a.y = box.min.y
  }
  function pose(p) {
    const { node, motion, progress: t } = p
    node.position.copy(p.pos)
    node.quaternion.identity()
    if (!motion || !t) return
    const v = motion.amount * t
    if (motion.kind === 'Slide') node.translateOnAxis(motion.axis, v)
    else if (motion.kind === 'Lift') node.position.z += v
    else node.rotateOnAxis(motion.axis, rad(v))
  }
  function follow(child, parent) {
    const a = parts[parent],
      b = parts[child]
    if (!a?.progress) return
    const q = a.node.quaternion
    b.node.position.sub(a.pos).applyQuaternion(q).add(a.node.position)
    b.node.quaternion.premultiply(q)
  }
  function cutAway() {
    const dir = camera.position.clone().sub(controls.target).normalize()
    const cut = [false, dir.x < -0.055, dir.x > 0.055, dir.y < -0.055, dir.y > 0.055]
    for (const [mesh, k] of planes) {
      const part = parts[mesh.parent.name]
      mesh.visible = !cut[k] || (part.group !== 'shell' && (part === active || part === focus))
    }
    if (parts.Lever) parts.Lever.node.visible = !cut[2] || focus?.group === 'entry'
  }
  function project() {
    const points = {}
    for (const [group, names] of Object.entries(groups)) {
      let point
      if (group === 'shell') point = vec(...room.floor)
      else {
        const p = focus?.group === group ? focus : parts[names[0]]
        point = p.node.localToWorld(p.anchor.clone())
      }
      point.project(camera)
      points[group] = [(1 + point.x) * 50, (1 - point.y) * 50]
    }
    avoidOverlap(points, host)
    callbacks.points(points)
  }
  function frame(now) {
    raf = 0
    for (const [p, { start, duration, from, to }] of tracks) {
      const t = T.MathUtils.clamp((now - start) / duration, 0, 1)
      p.progress = from + (to - from) * t * t * (3 - 2 * t)
      if (t >= 1) tracks.delete(p)
      dirty = true
    }
    if (dirty) {
      Object.values(parts).forEach(pose)
      for (const p of Object.values(parts)) if (p.parent) follow(p.name, p.parent)
      follow('Journal_two', 'Journal')
      if (active) {
        const { kind, amount } = active.motion
        const linear = kind === 'Slide' || kind === 'Lift'
        const value = Math.round(amount * active.progress * (linear ? 1000 : 1))
        callbacks.measure({
          part: active.name,
          group: active.group,
          kind,
          value: linear ? value + ' mm' : value + '°',
          ratio: active.progress,
        })
      } else callbacks.measure(null)
      renderer.shadowMap.needsUpdate = true
      dirty = false
    }
    cutAway()
    renderer.render(scene, camera)
    project()
    if (tracks.size) draw()
  }
  const reduce = matchMedia('(prefers-reduced-motion: reduce)')
  function move(p, to, delay = 0) {
    const from = p.progress
    if (!to && !from) {
      tracks.delete(p)
      return
    }
    const distance = Math.abs(to - from)
    if (!distance) {
      tracks.delete(p)
      return
    }
    tracks.set(p, {
      start: performance.now() + (reduce.matches ? 0 : delay),
      duration: reduce.matches ? 1 : Math.max(200, Math.min(1, distance) * 760),
      from,
      to,
    })
    draw()
  }
  function highlight() {
    for (const p of Object.values(parts)) {
      const color = p === focus ? 0x154ccc : p.group === hover ? 0x143f96 : p === active ? 0x083877 : 0
      for (const mesh of p.node.children) {
        const glow = mesh.material.emissive.copy(mesh.userData.baseGlow)
        if (color && p.name !== 'Architecture') glow.add(new T.Color(color))
      }
    }
    draw()
  }
  // Release the latch before swinging the door. Keep the appliance door
  // open while its drum turns, and carry mounted parts with their parent.
  const prerequisite = {
    Stove_door: 'Stove_latch',
    Washer_drum: 'Washer_portal',
    Dryer_drum: 'Dryer_portal',
  }
  function activate(part, automatic = false) {
    focus = parts[part]
    const next = focus?.motion ? focus : parts[associated[part]]
    const current = tracks.get(next)?.to ?? next?.progress
    const target = !automatic && current > 0.5 ? 0 : 1
    const before = parts[prerequisite[next?.name]]
    for (const p of Object.values(parts)) {
      if (p === next || p === before || (!p.progress && !tracks.has(p))) continue
      const closing = parts.Stove_door
      move(p, 0, p.name === 'Stove_latch' && closing?.progress ? closing.progress * 760 : 0)
    }
    if (next) {
      if (before && target) {
        move(before, 1)
        move(next, 1, (1 - before.progress) * 620)
      } else {
        move(next, target)
        if (before) move(before, 0, next.progress * 760)
      }
    }
    active = next
    dirty = true
    highlight()
  }
  const ray = new T.Raycaster()
  function hit(e) {
    const r = canvas.getBoundingClientRect()
    ray.setFromCamera(
      { x: (2 * (e.clientX - r.left)) / r.width - 1, y: 1 - (2 * (e.clientY - r.top)) / r.height },
      camera,
    )
    const first = ray
      .intersectObjects(meshes, false)
      .find((hit) => hit.object.visible && hit.object.parent.visible)
    return first ? parts[first.object.parent.name] : null
  }
  let down = null
  canvas.addEventListener(
    'pointerdown',
    (e) => {
      down = e.isPrimary && e.button === 0 ? { x: e.clientX, y: e.clientY } : null
      canvas.style.cursor = 'grabbing'
    },
    { signal },
  )
  canvas.addEventListener(
    'pointermove',
    (e) => {
      if (e.buttons) {
        if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) > 5) down = null
        return
      }
      if (e.pointerType === 'touch') return
      const p = hit(e)
      callbacks.hover(p?.group ?? null)
      canvas.style.cursor = p ? 'pointer' : 'grab'
    },
    { signal },
  )
  canvas.addEventListener(
    'pointerup',
    (e) => {
      canvas.style.cursor = 'grab'
      if (down && Math.hypot(e.clientX - down.x, e.clientY - down.y) <= 5) {
        const p = hit(e)
        callbacks.pick(p?.group ?? null, p?.name)
      }
      down = null
    },
    { signal },
  )
  canvas.addEventListener('pointerleave', () => callbacks.hover(null), { signal })
  canvas.addEventListener(
    'pointercancel',
    () => {
      down = null
    },
    { signal },
  )
  canvas.addEventListener('webglcontextlost', callbacks.fallback, { signal })
  const resize = new ResizeObserver(() => {
    const w = host.clientWidth,
      h = host.clientHeight
    if (!w || !h) return
    const span = Math.max(room.span, (room.span * 0.8 * w) / h)
    if (camera.isPerspectiveCamera) {
      camera.aspect = w / h
      camera.fov = T.MathUtils.radToDeg(2 * Math.atan((span * h) / (2 * w * vec(...room.eye).length())))
    } else
      Object.assign(camera, {
        left: -span / 2,
        right: span / 2,
        top: (span * h) / w / 2,
        bottom: (-span * h) / w / 2,
      })
    camera.updateProjectionMatrix()
    renderer.setSize(w, h, false)
    draw()
  })
  resize.observe(host)
  controls.addEventListener('change', draw)
  signal.addEventListener(
    'abort',
    () => {
      cancelAnimationFrame(raf)
      controls.dispose()
      resize.disconnect()
      scene.traverse((o) => {
        if (o.isMesh) {
          o.material.dispose()
        }
      })
      releaseLights()
      renderer.dispose()
      renderer.forceContextLoss()
      canvas.remove()
    },
    { once: true },
  )
  return {
    activate,
    hover(k) {
      hover = k
      highlight()
    },
    reset() {
      controls.reset()
      tracks.clear()
      for (const p of Object.values(parts)) p.progress = 0
      activate(null)
    },
  }
}
