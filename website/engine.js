import * as T from 'three'
import { loadAssets, materialLibrary } from './roomAssets.js'
import { OrbitControls } from 'three/addons/controls/OrbitControls.js'
import loadMujoco from '@mujoco/mujoco'
import wasm from '@mujoco/mujoco/mujoco.wasm?url'
import { simulate } from './simulation.js'

const V = (...a) => new T.Vector3(...a)
const clamp = (v, l = 0, h = 1) => Math.min(h, Math.max(l, v))
let init
const doors = {
  FreezerBin_1: 'FreezerDoor',
  FreezerBin_2: 'FreezerDoor',
  FreezerBin_3: 'FreezerDoor',
  icebox_vegBin: 'icebox_fridgeDoor',
}
const cabinetPartners = {
  BaseDoor_01: 'BaseDoor_02', BaseDoor_02: 'BaseDoor_01',
  BaseDoor_03: 'BaseDoor_04', BaseDoor_04: 'BaseDoor_03',
  BaseDoor_05: 'BaseDoor_06', BaseDoor_06: 'BaseDoor_05',
  ConsoleDoor_01: 'ConsoleDoor_02', ConsoleDoor_02: 'ConsoleDoor_01',
}
export const names = {
  BaseDoor_01: 'Pair 1 · Left door',
  BaseDoor_02: 'Pair 1 · Right door',
  BaseDoor_03: 'Pair 2 · Left door',
  BaseDoor_04: 'Pair 2 · Right door',
  BaseDoor_05: 'Pair 3 · Left door',
  BaseDoor_06: 'Pair 3 · Right door',
  ConsoleDoor_01: 'Console · Left glass door',
  ConsoleDoor_02: 'Console · Right glass door',
  ConsoleTray_1: 'Console · Top drawer',
  ConsoleTray_2: 'Console · Middle drawer',
  ConsoleTray_3: 'Console · Bottom drawer',
  ColdStorage: 'Fridge body',
  FoamPad: 'Blue block',
  HandController: 'Hand controller',
  Instructions: 'Instruction booklet',
  MobileBase: 'Mobile robot',
  Near_Base: 'Chair base',
  DeskSeat_Base: 'Desk chair base',
  Microwave: 'Microwave body',
  GlassTurntable: 'Glass turntable',
  PatchCord: 'Shelf cable',
  ReturnUnit: 'Console cabinet',
  ValetStand: 'Clothes rack',
  CornerStudy: 'Desk & shelves',
  FridgeDoor: 'Refrigerator',
  FreezerDoor: 'Freezer door',
  FreezerBin_2: 'Freezer bin',
  OvenDoor: 'Microwave',
  OvenRelease: 'Release button',
  OvenTimer: 'Timer dial',
  DeskTray_3: 'Desk drawer',
  Near_Seat: 'Swivel chair',
  DeskSeat_Seat: 'Desk chair',
  Pillow_West: 'Left pillow',
  Pillow_East: 'Right pillow',
  SensorYaw: 'Robot head',
  Backrest_West: 'Left backrest',
  Backrest_East: 'Right backrest',
  Vitrine_01: 'Glass door A',
  Vitrine_02: 'Glass door B',
  workbench_bench: 'Workbench',
  workbench_toolbox: 'Toolbox',
  workbench_taskLamp: 'Task lamp',
  stool_shopStool: 'Shop stool',
  drawerCab_steelCab: 'Steel cabinet',
  icebox_fridge: 'Fridge body',
  icebox_fridgeDoor: 'Refrigerator',
  icebox_vegBin: 'Vegetable bin',
  workbench_boxLid: 'Toolbox lid',
  stool_seatYaw: 'Swivel stool',
  drawerCab_drawer1: 'Top drawer',
  window_leftLeaf: 'Left window',
  window_rightLeaf: 'Right window',
  sinkRun_leftDrawer: 'Left drawer',
  sinkRun_rightDrawer: 'Right drawer',
  sash_lowerSash: 'Lower sash',
  sash_upperSash: 'Upper sash',
  sinkRun_toaster: 'Toaster',
  shoji_panelLeft: 'Left shoji',
  shoji_panelRight: 'Right shoji',
  cabinet_lowCabinet: 'Low cabinet',
  cabinet_slideLeft: 'Left panel',
  cabinet_slideRight: 'Right panel',
  cabinet_vase: 'Vase',
  cabinet_leafBranch: 'Branch',
  teaTable_teaTable: 'Tea table',
  teaTable_teaPot: 'Teapot',
  teaTable_potLid: 'Lid',
  teaTable_cupLeft: 'Left cup',
  teaTable_cupRight: 'Right cup',
  cushionL_cushionL: 'Middle cushion',
  cushionL_cushion01: 'Left cushion',
  cushionR_cushionR: 'Right cushion',
}
export function label(k) {
  const word = k.replaceAll('_', ' ').replace(/([a-z])([A-Z0-9])/g, '$1 $2')
  return names[k] || word[0].toUpperCase() + word.slice(1)
}
export async function createViewer(el, id, start, emit, signal, handle, onHover) {
  const base = id === 'lab' ? './homelab/' : './' + id + '/'
  const [[objects, buffer], mj] = await Promise.all([
    loadAssets(base, signal),
    (init ??= loadMujoco({ locateFile: () => wasm }).catch((e) => {
      init = null
      throw e
    })),
  ])
  signal.throwIfAborted()
  const renderer = new T.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' })
  const canvas = renderer.domElement
  el.appendChild(canvas)
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.7))
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = T.PCFShadowMap
  const scene = new T.Scene(),
    camera = new T.PerspectiveCamera(43, 1, 0.012, 90)
  camera.up.set(0, 0, 1)
  camera.position.set(6, -3, 4)
  const controls = new OrbitControls(camera, canvas)
  controls.minDistance = 0.26
  controls.maxDistance = 18
  controls.maxPolarAngle = Math.PI * 0.494
  controls.zoomSpeed = 0.85
  controls.enableDamping = true
  controls.dampingFactor = 0.15
  let dirty = true,
    fly = null,
    tracking = null,
    disposed = false,
    raf,
    selected = null,
    press = null,
    mode = 'Surface',
    hot = null
  controls.addEventListener('change', () => {
    dirty = true
  })
  controls.addEventListener('start', () => {
    fly = null
    tracking = null
  })
  const hemi = new T.HemisphereLight(0xeef2ff, 0xfff1e5, 1.62)
  hemi.position.set(0, 0, 1)
  scene.add(hemi)
  const sun = new T.DirectionalLight(0xfff5e8, 2.05)
  sun.position.set(5, -1, 9)
  sun.target.position.set(2, 3, 0)
  sun.castShadow = true
  sun.shadow.mapSize.set(2048, 2048)
  Object.assign(sun.shadow.camera, { left: -5, right: 5, top: 5, bottom: -5, near: 0.1, far: 20 })
  sun.shadow.normalBias = 0.004
  sun.shadow.bias = -0.00015
  sun.shadow.radius = 3
  scene.add(sun, sun.target)
  const [w, h] = { lab: [5.02, 6.62], 13: [4.25, 4.116], 18: [3.75, 2.978], 12: [3.674, 4.641] }[id]
  const center = V(w / 2, h / 2, 0.59)
  const world = simulate(mj, objects)
  const assets = materialLibrary(base, () => {
    dirty = true
  })
  const entries = Object.entries(objects),
    pickable = [],
    walls = [],
    items = []
  function wall(x, y, z, a, b, c) {
    const m = new T.Mesh(new T.BoxGeometry(a, b, c), new T.MeshStandardMaterial({ color: 0xe2e3e7 }))
    m.position.set(x, y, z)
    m.receiveShadow = true
    walls.push(m)
    scene.add(m)
  }
  wall(-0.06, h * 0.5, 1.2, 0.12, h, 2.4)
  wall(w * 0.5 - 0.06, h + 0.06, 1.2, w + 0.12, 0.12, 2.4)
  const colorWire = new T.LineBasicMaterial({ color: 0x1955dc, transparent: true, opacity: 0.47 })
  const edges = new T.EdgesGeometry(new T.BoxGeometry())
  // USD and MuJoCo both use Z for cylinder axes.
  const cylinderEdges = new T.EdgesGeometry(new T.CylinderGeometry(0.5, 0.5, 1, 20).rotateX(Math.PI / 2))
  for (const [name, b] of entries) {
    const structure = !b.kg && (name === 'shell_shell' || name === 'Envelope' || name === 'Ceiling')
    const group = (b.g = new T.Group())
    group.name = name
    group.position.fromArray(b.p)
    group.quaternion.fromArray(b.q)
    scene.add(group)
    b.name = name
    b.lines = new T.Group()
    b.lines.visible = false
    group.add(b.lines)
    for (const m of b.meshes) {
      const mesh = assets.meshFrom(m, buffer)
      const { alpha } = mesh.material.userData
      group.add(mesh)
      mesh.castShadow = !structure && alpha > 0.6
      mesh.receiveShadow = true
      if (b.kg || b.joint) pickable.push(mesh)
    }
    for (const box of b.boxes) {
      const q = new T.Quaternion().fromArray(box.q)
      if (!structure) {
        const line = new T.LineSegments(box.cylinder ? cylinderEdges : edges, colorWire)
        line.position.fromArray(box.p)
        line.quaternion.copy(q)
        line.scale.fromArray(box.s)
        b.lines.add(line)
      }
    }
    b.bounds = new T.Box3().setFromObject(group)
    b.mid = b.bounds.getCenter(V())
    b.center = group.worldToLocal(b.mid.clone())
  }
  for (const [, b] of entries) {
    if (b.joint || b.kg)
      items.push({
        name: b.name,
        kind: b.kind,
        family: b.root.base ? label(b.root.name) : b.loose ? 'Free objects' : 'Fixtures',
      })
  }
  const groups = Object.groupBy(items, (item) => item.family)
  const midpoint = (b) => b.g.localToWorld(b.center.clone())
  function partner(b) {
    return objects[cabinetPartners[b.name]]
  }
  function notify(b) {
    const mate = partner(b)
    const offset = b.g.position
      .clone()
      .sub(V(...b.p))
      .multiplyScalar(1000)
      .toArray()
      .map(Math.round)
    emit({
      name: b.name,
      kg: b.kg,
      joint: b.joint,
      kind: b.kind,
      base: b.base,
      loose: b.loose,
      offset,
      root: b.parent && b.root.kg ? b.root.name : null,
      boxes: b.boxes.length,
      amount: world.amount(b),
      command: world.command(b),
      pair: mate ? { other: mate.name, open: [b, mate].every((door) => (world.command(door) ?? world.amount(door)) > 0.5) } : null,
      force: world.drag ? world.drag.force.length() : null,
      friction: b.friction ?? 0.55,
      casters: casterStats(b),
      items,
      groups,
    })
  }
  function view(pos, to, snap = false) {
    fly = { p: camera.position.clone(), t: controls.target.clone(), pos, to, time: performance.now() }
    if (snap) {
      camera.position.copy(pos)
      controls.target.copy(to)
      fly = null
      controls.update()
    }
    dirty = true
  }
  function home(snap = false) {
    tracking = null
    let factor = Math.max(1, 1.38 / camera.aspect) * (id === 'lab' ? 1.08 : 0.78)
    view(center.clone().addScaledVector(V(6.64, -5.6, 5.43), factor), center.clone(), snap)
  }
  function focus(b) {
    tracking = b.root.kg ? { body: b.root, previous: b.root.g.position.clone() } : null
    const k = b.name
    let aim = midpoint(b),
      offset = V(1.4, -0.57, 0.64)
    if (/^Fridge|^Freezer/.test(k)) {
      offset = V(1.99, -0.93, 0.53)
    }
    if (k.startsWith('DeskTray')) {
      offset = V(0.63, -1.47, 0.7)
    }
    if (k.includes('Pillow')) {
      offset = V(-1.15, -1.72, 1.35)
    }
    if (/^Vitrine|^Overhead/.test(k)) offset = V(1.95, -0.9, 0.46)
    if (k.endsWith('_Seat')) offset = V(1.2, 1.26, 0.97)
    if (k.startsWith('Oven')) offset = V(1.05, 0.59, 0.45)
    // Keep the meeting stile centered when alternating between the two leaves.
    if (partner(b)) {
      const consoleDoor = k.startsWith('ConsoleDoor_')
      const bay = Math.floor((Number(k.slice(-2)) - 1) / 2)
      aim = b.root.g.localToWorld(consoleDoor ? V(0.468, 0.93675, 0.546) : V(0.595, (bay + 0.5) * 1.049, 0.4875))
      const extra = Math.max(1, 1.27 / camera.aspect)
      if (consoleDoor) {
        aim.x += 0.19
        offset = V(0.34, 1.72, 0.61)
      } else {
        aim.x += 0.16
        offset = [V(0.46, 0.08, 1.36), V(0.88, 0.21, 1.4), V(1.51, 0.08, 0.67)][bay]
      }
      offset.multiplyScalar(extra / Math.max(1, 0.95 / camera.aspect))
    } else if (k.startsWith('ConsoleTray_')) {
      aim = b.root.g.localToWorld(V(0.558, 0.548, 0.545))
      offset = V(0.43, 1.64, 0.52)
    }
    if (k === 'SensorYaw') offset = V(-1.03, -0.82, 0.39)
    if (/^(Port|Starboard|MobileWheel)/.test(k)) {
      aim = new T.Box3().setFromObject(b.g).getCenter(V())
      offset = V(-1.16, k.startsWith('Starboard') ? 0.88 : -0.88, 0.45)
    }
    if (k.startsWith('workbench') || k.startsWith('drawerCab')) offset = V(0.46, -1.6, 0.83)
    if (k.includes('Yaw') && id !== 'lab') offset = V(1.3, 1.1, 0.93)
    if (k.includes('ovenDoor')) offset = V(1.18, 0.52, 0.48)
    if (k.startsWith('icebox')) offset = V(2.13, -1.03, 0.63)
    if (k.startsWith('window')) offset = V(2, -1.1, 0.53)
    if (k.startsWith('sash')) offset = V(2.05, -0.2, 0.41)
    if (k.startsWith('shoji')) offset = V(0.62, -3, 0.64)
    if (k.startsWith('cabinet_slide')) offset = V(1.25, -0.38, 0.41)
    if (b.base || b.loose) {
      aim = midpoint(b)
      const size = b.bounds.getSize(V()).length()
      offset = V(1, -0.67, 0.86)
        .normalize()
        .multiplyScalar(Math.max(0.45, 1.38 * size))
      if (b.loose)
        offset = V(0.8, -0.4, 1.3)
          .normalize()
          .multiplyScalar(Math.max(0.38, size * 1.52))
      if (k === 'GlassTurntable') offset = V(0.75, 0.08, 0.19)
      if (k === 'PatchCord') offset = V(0.57, 0.1, 0.09)
      if (k === 'MobileBase' || k === 'Dock' || k.startsWith('Backrest')) offset.x *= -1
      if (k === 'ReturnUnit' || k === 'Instructions' || k === 'HandController') offset.y *= -1
    } else if (/Wheel|Fork|Jaw|Wrist|OvenTimer|OvenRelease/.test(k)) {
      aim = midpoint(b)
      offset = aim.clone().sub(midpoint(b.root))
      offset.z = 0
      if (offset.lengthSq() < 0.0001) offset.set(1, 0, 0)
      offset.normalize().multiplyScalar(0.48)
      offset.z = 0.2
      if (k.includes('Wheel')) {
        const axle = world.axis(b)
        offset.copy(axle.multiplyScalar(axle.dot(offset) < 0 ? -0.37 : 0.37))
        offset.z += 0.13
      }
      if (k.startsWith('Oven')) offset = V(0.58, 0.09, 0.09)
    } else if (/^Port|^Starboard/.test(k)) {
      aim = midpoint(b)
    }
    view(aim.clone().addScaledVector(offset, Math.max(1, 0.95 / camera.aspect)), aim)
  }
  function select(k, zoom = true) {
    const b = objects[k]
    if (!b) return
    selected = b
    notify(b)
    dirty = true
    if (zoom) {
      const cover = doors[k] || { GlassTurntable: 'OvenDoor', PatchCord: 'Vitrine_01' }[k]
      if (cover) move(1, objects[cover])
      focus(b)
    }
  }
  function move(value, b = selected) {
    world.move(b, value)
    if (selected === b) notify(b)
    dirty = true
  }
  function toggle(b = selected) {
    if (b?.joint) {
      const j = b.joint,
        v = world.amount(b)
      if (j.lo < 0 && j.hi > 0) move(Math.abs(v) > 0.03 ? 0 : 0.65, b)
      else move(j.spin ? (v + 0.25) % 1 : v > 0.5 ? 0 : 1, b)
    } else if (b?.loose) world.push(b, V(0, 0, 33))
  }
  function sync() {
    for (const b of world.moving) {
      world.pos(b, b.g.position)
      world.rot(b, b.g.quaternion)
    }
  }
  function reset() {
    cancel()
    world.reset()
    sync()
    if (selected) notify(selected)
    home()
  }
  function style(next) {
    mode = next
    dirty = true
    for (const [, b] of entries) {
      b.lines.visible = next === 'Collision'
      for (const child of b.g.children)
        if (child.isMesh) {
          const m = child.material,
            { alpha, frost } = m.userData
          m.wireframe = next === 'Mesh'
          m.opacity = next === 'Collision' && b.kg ? 0.18 : alpha
          m.transparent = frost || m.opacity < 1
          m.depthWrite = next !== 'Collision' || !b.kg
          m.needsUpdate = true
        }
    }
  }
  const ray = new T.Raycaster()
  function aimRay(e) {
    const rect = canvas.getBoundingClientRect()
    ray.setFromCamera(
      new T.Vector2(
        ((e.clientX - rect.x) / rect.width) * 2 - 1,
        1 - ((e.clientY - rect.y) / rect.height) * 2,
      ),
      camera,
    )
    return ray.ray
  }
  function hit(e) {
    aimRay(e)
    return ray
      .intersectObjects(pickable, false)
      .find((x) => x.object.material.opacity > 0.24 || mode === 'Collision')
  }
  // A small lever arm lets the handle turn a wheel or knob whose origin is
  // exactly on its bearing. Direct mesh grabs always use the actual ray hit.
  function graspPoint(b) {
    const pt = midpoint(b)
    if (!b.joint || b.joint.slide) return b.base ? world.com(b) : pt
    const axis = world.axis(b)
    const radius = pt.clone().sub(b.g.position).projectOnPlane(axis)
    if (/Wheel/.test(b.name))
      return b.g.position
        .clone()
        .addScaledVector(V(0, 0, 1).applyQuaternion(b.g.quaternion), (b.boxes[0].s[0] * 0.84) / 2)
    if (radius.length() < 0.021) {
      const lever = V(1, 0, 0).applyQuaternion(b.g.quaternion).projectOnPlane(axis)
      if (lever.lengthSq() < 0.01) lever.set(0, 0, 1).applyQuaternion(b.g.quaternion).projectOnPlane(axis)
      pt.addScaledVector(
        lever.normalize(),
        b.name.includes('Seat') ? 0.17 : b.name.includes('Fork') ? -0.023 : 0.018,
      )
    }
    return pt
  }
  function casterStats(b) {
    const prefix = b.root.name.split('_')[0]
    if (!objects[prefix + '_Fork1']) return null
    return Array.from({ length: 5 }, (_, i) => {
      const fork = objects[prefix + '_Fork' + (i + 1)]
      const wheel = objects[prefix + '_Wheel' + (i + 1)]
      const direction = V(1, 0, 0).applyQuaternion(fork.g.quaternion)
      return {
        angle: Math.atan2(direction.y, direction.x),
        rpm: Math.round((world.data.qvel[wheel.vi] * 30) / Math.PI),
        key: wheel.name,
      }
    })
  }
  const tether = document.createElementNS('http://www.w3.org/2000/svg', 'svg')
  tether.classList.add('tether')
  tether.innerHTML = '<line/><circle r="4"/><circle r="7"/>'
  el.appendChild(tether)
  const screenPoint = (p) => {
    const v = p.clone().project(camera)
    return [((1 + v.x) * el.clientWidth) / 2, ((1 - v.y) * el.clientHeight) / 2]
  }
  function showPull() {
    tether.style.display = world.drag ? 'block' : 'none'
    if (!world.drag) return
    const [line, anchor, target] = tether.children
    for (const [n, dot, point] of [
      [1, anchor, world.drag.point],
      [2, target, world.drag.target],
    ]) {
      const [x, y] = screenPoint(point)
      line.setAttribute('x' + n, x)
      line.setAttribute('y' + n, y)
      dot.setAttribute('cx', x)
      dot.setAttribute('cy', y)
    }
  }
  function down(e) {
    if (e.button !== 0 || e.altKey || press || !e.isPrimary) return
    const viaHandle = e.currentTarget === handle
    const pick = viaHandle ? null : hit(e)
    if (!pick && !viaHandle) return
    let b = viaHandle ? selected : objects[pick.object.parent.name]
    const whole = e.shiftKey && b.parent && b.root.kg
    if (whole) b = b.root
    fly = null
    tracking = null
    select(b.name, false)
    controls.enabled = false
    e.currentTarget.setPointerCapture(e.pointerId)
    e.stopImmediatePropagation()
    const point = whole ? world.com(b) : viaHandle ? graspPoint(b) : pick.point
    const view = camera.getWorldDirection(V())
    const normal = view.clone()
    const axis = b.joint ? world.axis(b) : null
    const horizontal =
      b.base || e.shiftKey || (axis && (b.joint.slide ? Math.abs(axis.z) < 0.1 : Math.abs(axis.z) > 0.95))
    if (horizontal && Math.abs(view.z) > 0.14) normal.set(0, 0, 1)
    else if (!horizontal && axis && !b.joint.slide && Math.abs(axis.dot(view)) > 0.35) normal.copy(axis)
    const plane = new T.Plane().setFromNormalAndCoplanarPoint(normal, point)
    const start = aimRay(e).intersectPlane(plane, V()) || point
    const scale = whole
      ? Math.min(1, camera.position.distanceTo(point) / camera.position.distanceTo(start))
      : 1
    press = {
      b,
      pointer: e.pointerId,
      x: e.clientX,
      y: e.clientY,
      plane,
      point,
      horizontal,
      start,
      scale,
      lift: 0,
    }
    canvas.style.cursor = 'grabbing'
  }
  function drag(e) {
    if (!press) {
      if (e.buttons || e.pointerType === 'touch' || e.currentTarget === handle) return
      const next = objects[hit(e)?.object.parent.name] ?? null
      if (hot !== next) {
        hot = next
        onHover?.(
          hot && {
            name: label(hot.name),
            action: hot.joint ? (hot.joint.slide ? 'slide' : 'rotate') : hot.loose ? 'lift' : 'pull',
          },
        )
        dirty = true
      }
      canvas.style.cursor = hot ? 'grab' : 'move'
      return
    }
    if (press.pointer !== e.pointerId) return
    const { b, x, y, plane, point, start, horizontal } = press
    if (!world.drag && Math.hypot(e.clientX - x, e.clientY - y) < 3) return
    const pt = aimRay(e).intersectPlane(plane, V())
    if (!pt) return
    const spring = world.drag || world.grab(b, point, horizontal)
    spring.target.copy(pt).sub(start).multiplyScalar(press.scale).clampLength(0, 2).add(point)
    if (horizontal) spring.target.z = point.z
    spring.target.z += press.lift
    dirty = true
  }
  function lift(e) {
    if (!press) return
    e.preventDefault()
    e.stopImmediatePropagation()
    const spring = world.drag || world.grab(press.b, press.point, false)
    spring.horizontal = false
    const h = clamp(press.lift - Math.sign(e.deltaY) * 0.075, -1, 1.8)
    spring.target.z += h - press.lift
    press.lift = h
  }
  function up(e) {
    if (!press || press.pointer !== e.pointerId) return
    const { b } = press
    if (world.drag) world.release()
    else if (e.type === 'pointerup' && b.joint) toggle(b)
    press = null
    controls.enabled = true
    canvas.style.cursor = 'grab'
    dirty = true
    notify(b)
  }
  function cancel() {
    if (press) up({ pointerId: press.pointer })
  }
  function nudge(e) {
    const b = selected
    if (e.key === 'Enter' || e.key === ' ') {
      e.preventDefault()
      if (!e.repeat) toggle(b)
      return
    }
    if (!['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return
    e.preventDefault()
    const step = ['ArrowLeft', 'ArrowDown'].includes(e.key) ? -1 : 1
    if (b.joint) {
      const dest = world.amount(b) + step * 0.05
      move(b.joint.spin ? (dest + 1) % 1 : dest, b)
    } else {
      const axis = e.shiftKey ? 'z' : ['ArrowLeft', 'ArrowRight'].includes(e.key) ? 'x' : 'y'
      const force = V()
      force[axis] = step * (axis === 'z' ? 22 : 11)
      world.push(b, force)
    }
  }
  el.parentElement.addEventListener('wheel', lift, { capture: true, passive: false })
  for (const target of [canvas, handle].filter(Boolean)) {
    target.addEventListener('pointerdown', down, true)
    target.addEventListener('pointermove', drag)
    target.addEventListener('lostpointercapture', up)
  }
  handle?.addEventListener('keydown', nudge)
  window.addEventListener('pointerup', up)
  window.addEventListener('pointercancel', up)
  window.addEventListener('blur', cancel)
  canvas.addEventListener('pointerleave', () => {
    hot = null
    onHover?.(null)
    dirty = true
  })
  const resize = () => {
    const { clientWidth: x, clientHeight: y } = el
    if (x && y) {
      renderer.setSize(x, y)
      camera.aspect = x / y
      camera.updateProjectionMatrix()
      dirty = true
    }
  }
  const obs = new ResizeObserver(resize)
  obs.observe(el)
  resize()
  home(true)
  const defaultKey = {
    lab: 'FridgeDoor',
    13: 'workbench_boxLid',
    18: 'icebox_fridgeDoor',
    12: 'shoji_panelLeft',
  }[id]
  select(start || defaultKey, !!start)
  if (start && selected?.joint) move(selected.joint.spin ? 0.25 : start === 'SensorYaw' ? 0.52 : 1)
  let lastReport = 0,
    prev = performance.now(),
    acc = 0
  function frame(now) {
    if (disposed) return
    raf = requestAnimationFrame(frame)
    let dt = clamp((now - prev) / 1000, 0, 0.1)
    prev = now
    if (tracking) {
      const { body, previous } = tracking
      const delta = body.g.position.clone().sub(previous)
      if (fly) {
        fly.pos.add(delta)
        fly.to.add(delta)
      } else {
        camera.position.add(delta)
        controls.target.add(delta)
      }
      previous.copy(body.g.position)
    }
    if (fly) {
      const t = clamp((now - fly.time) / 740)
      let v = t * t * (3 - 2 * t)
      camera.position.lerpVectors(fly.p, fly.pos, v)
      controls.target.lerpVectors(fly.t, fly.to, v)
      if (t === 1) fly = null
      dirty = true
    }
    controls.update()
    acc += dt
    let steps = 0
    while (acc >= world.dt) {
      world.step()
      acc -= world.dt
      steps++
    }
    if (steps) {
      // MuJoCo advances all DOFs together, including parts that were never picked.
      // Skip costly WebGL frames when the room has settled.
      dirty ||= !!world.drag || world.data.qvel.some((v) => Math.abs(v) > 0.003)
      if (dirty) sync()
      if (selected && now - lastReport > 64) {
        notify(selected)
        lastReport = now
      }
    }
    if (!dirty) return
    walls[0].visible = camera.position.x > 0
    walls[1].visible = camera.position.y < h
    for (const [, b] of entries)
      for (const m of b.g.children)
        if (m.isMesh) m.material.emissive.setHex(b === hot ? 0x143a86 : b === selected ? 0x06142e : 0)
    renderer.render(scene, camera)
    showPull()
    if (handle && selected) {
      const ndc = graspPoint(selected).project(camera)
      handle.classList.toggle('pulling', !!world.drag)
      const x = ((1 + ndc.x) * el.clientWidth) / 2,
        y = ((1 - ndc.y) * el.clientHeight) / 2
      handle.hidden = ndc.z > 1 || ndc.z < -1 || x < 0 || y < 0 || x > el.clientWidth || y > el.clientHeight
      handle.style.transform = 'translate3d(' + x + 'px,' + y + 'px,0) translate(-50%,-50%)'
    }
    dirty = false
  }
  // A gallery simulation can remain mounted while the reader explores other sections.
  const visibility = new IntersectionObserver(([entry]) => {
    if (disposed) return
    cancelAnimationFrame(raf)
    if (entry.isIntersecting) {
      dirty = true
      prev = performance.now()
      frame(prev)
    } else cancel()
  })
  visibility.observe(el)
  frame(performance.now())
  return {
    select,
    home,
    reset,
    toggle,
    movePair(value) {
      const mate = selected && partner(selected)
      if (!mate) return
      move(value, mate)
      move(value)
    },
    move,
    style,
    strength: world.setStrength,
    disengage() {
      world.disengage(selected)
      notify(selected)
    },
    focus: () => focus(selected),
    dispose() {
      disposed = true
      cancelAnimationFrame(raf)
      obs.disconnect()
      visibility.disconnect()
      controls.dispose()
      el.parentElement?.removeEventListener('wheel', lift, true)
      tether.remove()
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', up)
      window.removeEventListener('blur', cancel)
      handle?.removeEventListener('keydown', nudge)
      for (const target of [canvas, handle].filter(Boolean)) {
        target.removeEventListener('pointerdown', down, true)
        target.removeEventListener('pointermove', drag)
        target.removeEventListener('lostpointercapture', up)
      }
      scene.traverse((m) => {
        m.geometry?.dispose()
        m.material?.dispose()
      })
      assets.dispose()
      world.dispose()
      sun.shadow.dispose()
      renderer.dispose()
      canvas.remove()
    },
  }
}
