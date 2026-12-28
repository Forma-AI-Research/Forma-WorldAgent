// MuJoCo runs only for the live sandbox. Recorded motion has its own
// immutable tracks sampled from Isaac Sim and never changes this solver.
import initMuJoCo from '@mujoco/mujoco'
import wasm from '@mujoco/mujoco/mujoco.wasm?url'
import { Vector3, Quaternion } from 'three'
const clamp = (v, a, b) => Math.max(a, Math.min(b, v))
const rad = Math.PI / 180
let modulePromise
export function loadEngine() {
  return (modulePromise ??= initMuJoCo({ locateFile: () => wasm }).catch((e) => {
    modulePromise = null
    throw e
  }))
}
function fromWxyz(q, v, offset) {
  return q.set(v[offset + 1], v[offset + 2], v[offset + 3], v[offset])
}
const signed = (a, b) => (Math.abs(a) > Math.abs(b) ? a : b)
export function makeSimulation(mj, pack) {
  const model = mj.MjModel.from_xml_string(pack.xml)
  const d = new mj.MjData(model)
  const links = pack.bodies,
    byName = new Map(links.map((l) => [l.name, l]))
  const dynamic = links.filter((b) => b.kg > 0)
  const servo = new Map()
  let grab = null,
    impulse = null,
    timeLeft = 0.5,
    previousTime = 0
  const dt = 0.0025
  function wake(t = 1.33) {
    timeLeft = Math.max(timeLeft, t)
  }
  for (const [i, b] of links.entries()) {
    b.id = i + 1
    if (!b.kg) continue
    const k = (b.jid = model.body_jntadr[b.id])
    b.q = model.jnt_qposadr[k]
    b.v = model.jnt_dofadr[k]
    b.mass = model.body_subtreemass[b.id]
    b.inertia = model.dof_M0[b.v]
    if (b.joint) {
      const j = b.joint
      b.unit = j.slide ? 1 : rad
      b.lo = j.spin ? -2 * Math.PI : j.lo * b.unit
      b.hi = j.spin ? 2 * Math.PI : j.hi * b.unit
      // A quarter-turn rolls the cart about 7–11 cm. Leave full travel
      // available on the slider without driving a parked cart into a wall.
      b.open = j.rolling === 'wheel' ? Math.PI / 2 : j.spin ? Math.PI : signed(b.lo, b.hi) * 0.84
      b.spring0 = model.qpos_spring[b.q]
      b.strong = j.stiffness >= 5000
      b.track = j.slide && /^(Drape|Drapery|Voile|Curtain|Sheer|Blackout)/.test(b.name)
      b.shade = /^(Reading|Shelf)_shade$/.test(b.name)
      b.damper = model.dof_damping[b.v]
    } else {
      for (let j = 0; j < 6; j++)
        model.dof_damping[b.v + j] =
          model.dof_M0[b.v + j] * (j < 3 ? (b.linearDamping ?? 0.14) : (b.angularDamping ?? 0.224))
    }
  }
  function reset() {
    servo.clear()
    grab = impulse = null
    for (const b of dynamic) {
      if (b.strong || b.shade) model.qpos_spring[b.q] = b.spring0
      if (b.track || b.joint?.rolling) model.dof_damping[b.v] = b.damper
    }
    mj.mj_resetData(model, d)
    mj.mj_forward(model, d)
    previousTime = 0
    wake(0.53)
  }
  reset()
  const readValue = (b) => d.qpos[b.q]
  const command = (b) => servo.get(b)?.goal ?? readValue(b)
  const tmp = new Vector3(),
    q = new Quaternion()
  function target(b, value) {
    if (!b?.joint || b.joint.coupled) return
    const j = b.joint
    if (j.requires && Math.abs(value) > 0.0001) {
      for (const [key, v] of Object.entries(j.requires)) {
        const parent = byName.get(key)
        if (parent) target(parent, v * parent.unit)
      }
    }
    if (Math.abs(value) < 0.005 && b.name === 'Oven_glass') target(byName.get('Oven_rack'), 0)
    const state = servo.get(b) ?? { input: readValue(b) }
    state.goal = clamp(value, b.lo, b.hi)
    // Hand-guided motion overcomes the brake on a resting curtain rail.
    // For a loaded caster, damp the axle implicitly while turning it.
    if (b.track) model.dof_damping[b.v] = Math.min(b.damper, 2.6 * b.mass)
    if (j.rolling) model.dof_damping[b.v] = j.rolling === 'wheel' ? 3.6 : 1.72
    servo.set(b, state)
    wake(Math.max(2.45, 1.15 + Math.abs(state.goal - state.input) / rateFor(b)))
  }
  function rateFor(b) {
    return b.track ? .346 : b.joint.slide ? .496 : b.name === 'Jib' ? .454 : b.strong ? 1.007 : 2.11
  }
  function forceStep(b, s) {
    const j = b.joint
    if (b.name === 'Oven_rack' && s.goal > 0.003 && readValue(byName.get('Oven_glass')) < 1.435) return
    if (b.name === 'Oven_glass' && s.goal < 1.4 && readValue(byName.get('Oven_rack')) > 0.018) return
    // Rate limits keep full slider jumps from instantly accelerating a door.
    const rate = rateFor(b)
    s.input += clamp(s.goal - s.input, -rate * dt, rate * dt)
    if (b.strong || b.shade) {
      model.qpos_spring[b.q] = s.input + b.spring0
      return
    }
    const err = s.input - readValue(b),
      v = d.qvel[b.v]
    if (j.rolling) {
      const k = j.rolling === 'wheel' ? 103 : 58
      const limit = Math.min(j.force, 18)
      d.qfrc_applied[b.v] = clamp(k * err, -limit, limit)
      return
    }
    // The thin conveyor rollers also carry the load of a resting carton.
    const wn = j.belt ? 49 : j.slide ? 22 : 18
    const demand = b.inertia * (wn * wn * err - 1.89 * wn * v) + d.qfrc_bias[b.v] - d.qfrc_passive[b.v]
    const cap = b.track ? Math.max(j.force, b.mass * 10) : Math.max(0.018, j.force)
    d.qfrc_applied[b.v] = clamp(demand, -cap, cap)
  }
  function release(b) {
    if (!b) return
    servo.delete(b)
    if (b.strong) model.qpos_spring[b.q] = readValue(b)
    if (b.shade) model.qpos_spring[b.q] = readValue(b) + b.spring0
    if (b.track || b.joint?.rolling) model.dof_damping[b.v] = b.damper
    wake()
  }
  function begin(b, point, plane) {
    if (!b?.kg || b.joint) return null
    const offset = point.clone().sub(b.node.position).applyQuaternion(q.copy(b.node.quaternion).invert())
    grab = { b, offset, goal: point.clone(), point: point.clone(), plane }
    impulse = null
    wake()
    return grab
  }
  function end() {
    grab = null
    wake(1.53)
  }
  function kick(b, direction, shot = false) {
    if (!b || b.joint || !b.kg) return
    const f = direction
      .clone()
      .normalize()
      .multiplyScalar(b.mass * (shot ? 158 : 12))
    impulse = { b, f, steps: shot ? 13 : 39 }
    wake(shot ? 7 : 2.45)
  }
  const pos = new Vector3(),
    com = new Vector3(),
    arm = new Vector3(),
    vel = new Vector3(),
    force = new Vector3(),
    torque = new Vector3()
  function dragStep() {
    const { b, goal, offset, point, plane } = grab
    fromWxyz(q, d.xquat, b.id * 4)
    pos.fromArray(d.xpos, b.id * 3)
    com.fromArray(d.xipos, b.id * 3)
    point.copy(offset).applyQuaternion(q).add(pos)
    arm.copy(point).sub(com)
    // Free joints use a local angular velocity and a world translation.
    vel
      .fromArray(d.qvel, b.v + 3)
      .applyQuaternion(q)
      .cross(arm)
      .add(tmp.fromArray(d.qvel, b.v))
    force
      .copy(goal)
      .sub(point)
      .multiplyScalar(b.mass < 2 ? 402 : 288)
      .addScaledVector(vel, b.mass < 2 ? -35 : -32)
    if (plane === 'floor') force.z = 0
    else force.z += 9.81
    force.clampLength(0, plane === 'floor' ? 12.4 : b.mass < 2 ? 43 : 26).multiplyScalar(b.mass)
    torque.crossVectors(arm, force).multiplyScalar(b.mass < 2 ? 0.67 : 0.78)
    force.toArray(d.xfrc_applied, b.id * 6)
    torque.toArray(d.xfrc_applied, b.id * 6 + 3)
  }
  function step() {
    mj.mj_step1(model, d)
    d.qfrc_applied.fill(0)
    d.xfrc_applied.fill(0)
    for (const [b, s] of servo) forceStep(b, s)
    if (grab) dragStep()
    if (impulse) {
      impulse.f.toArray(d.xfrc_applied, 6 * impulse.b.id)
      if (--impulse.steps <= 0) impulse = null
    }
    mj.mj_step2(model, d)
  }
  let left = 0
  function tick(now) {
    const delta = previousTime ? Math.min(0.047, (now - previousTime) / 1000) : dt
    previousTime = now
    if (timeLeft <= 0 && !grab && !impulse) return false
    left += delta
    let count = 0
    const started = performance.now()
    while (left >= dt && count < 18) {
      step()
      left -= dt
      timeLeft -= dt
      count++
      if (count % 3 === 0 && performance.now() - started > 12) break
    }
    left = Math.min(left, 0.02)
    if (timeLeft <= 0 && !grab && d.qvel.some((v) => Math.abs(v) > 0.034)) timeLeft = 0.36
    return count > 0
  }
  function sync() {
    for (const b of dynamic) {
      const k = b.id
      b.node.position.fromArray(d.xpos, 3 * k)
      fromWxyz(b.node.quaternion, d.xquat, k * 4)
    }
  }
  return {
    reset,
    begin,
    end,
    kick,
    target,
    release,
    readValue,
    command,
    tick,
    sync,
    byName,
    get grab() {
      return grab
    },
    get active() {
      return !!(grab || impulse || timeLeft > 0)
    },
    isDriven: (b) => servo.has(b),
    axis: (b, r = new Vector3()) => r.fromArray(d.xaxis, b.jid * 3),
    destroy() {
      d.delete()
      model.delete()
    },
  }
}
