import { Quaternion, Vector3 as V } from 'three'
import { dt, sceneXML } from './mjcf.js'

const clamp = (x, a, b) => Math.max(a, Math.min(b, x))
const covers = {
  FreezerBin_1: 'FreezerDoor',
  FreezerBin_2: 'FreezerDoor',
  FreezerBin_3: 'FreezerDoor',
  icebox_vegBin: 'icebox_fridgeDoor',
}

export function simulate(mj, objects) {
  const { xml, ordered } = sceneXML(objects)
  const model = mj.MjModel.from_xml_string(xml)
  const data = new mj.MjData(model)
  const moving = ordered.filter((b) => b.kg)
  const limited = moving.filter((b) => b.joint?.maxForce)
  const drives = new Map()
  let drag = null,
    pulse = null,
    strength = 1
  ordered.forEach((b, i) => {
    b.id = i + 1
    if (!b.kg) return
    b.mass = model.body_subtreemass[b.id]
    b.jid = model.body_jntadr[b.id]
    b.qi = model.jnt_qposadr[b.jid]
    b.vi = model.jnt_dofadr[b.jid]
    b.inertia = model.dof_M0[b.vi]
    b.bearing = b.joint?.spin && /Wheel|Fork/.test(b.name)
    if (!b.joint) {
      for (let k = 0; k < 6; k++) {
        model.dof_damping[b.vi + k] =
          model.dof_M0[b.vi + k] * (k < 3 ? (b.linearDamping ?? 0.18) : (b.angularDamping ?? 0.25))
      }
    }
  })
  const pos = (b, v = new V()) => v.fromArray(data.xpos, 3 * b.id)
  const rot = (b, q = new Quaternion()) => {
    const i = 4 * b.id,
      a = data.xquat
    return q.set(a[i + 1], a[i + 2], a[i + 3], a[i])
  }
  const com = (b, v = new V()) => v.fromArray(data.xipos, 3 * b.id)
  const axis = (b, v = new V()) => v.fromArray(data.xaxis, 3 * b.jid)
  const amount = (b) => {
    if (!b.joint) return 0
    const f = data.qpos[b.qi] / b.range
    if (b.joint.spin) return Math.abs(f - Math.round(f)) < 0.00005 ? 0 : f - Math.floor(f)
    return clamp(f, b.min, 1)
  }
  function disengage(b) {
    drives.delete(b)
    if (b.bearing) model.dof_damping[b.vi] = b.damping
  }
  function reset() {
    drag = pulse = null
    for (const part of drives.keys()) disengage(part)
    mj.mj_resetData(model, data)
    mj.mj_forward(model, data)
  }
  function move(b, value) {
    if (!b?.joint) return
    if (covers[b.name] && value > 0) move(objects[covers[b.name]], 1)
    if (value < 0.98)
      for (const [bin, door] of Object.entries(covers)) if (door === b.name) move(objects[bin], 0)
    let goal = clamp(value, b.min, 1) * b.range
    if (b.joint.spin) goal += Math.round((data.qpos[b.qi] - goal) / b.range) * b.range
    if (b.bearing) model.dof_damping[b.vi] = 0.14
    drives.set(b, goal)
  }
  function command(b) {
    if (!drives.has(b)) return null
    const value = drives.get(b) / b.range
    return b.joint.spin ? value - Math.floor(value) : value
  }
  // Manual controls command bounded joint efforts. Contacts, end stops and the
  // reaction on the parent are still resolved by MuJoCo.
  function actuate(b, goal) {
    const door = objects[covers[b.name]]
    if (door && goal !== 0 && amount(door) < (door.name === 'FreezerDoor' ? 0.988 : 0.9)) return
    if (
      goal / b.range < 0.98 &&
      Object.entries(covers).some(([bin, k]) => k === b.name && amount(objects[bin]) > 0.035)
    )
      return
    const v = data.qvel[b.vi],
      err = goal - data.qpos[b.qi]
    // The slider acts as an external hand on the rim. Its brake is implicit
    // so that even a small wheel can be turned under the chair's full load.
    if (b.bearing) {
      data.qfrc_applied[b.vi] = clamp(err * 4, -1.8, 1.8)
      return
    }
    const limit = Math.max(b.joint.maxForce ?? 5, b.inertia * 25)
    const accel = clamp(380 * err, -105, 105) - 34 * v
    const force = b.inertia * accel + data.qfrc_bias[b.vi] - data.qfrc_passive[b.vi]
    data.qfrc_applied[b.vi] += clamp(force, -limit, limit)
  }
  function grab(b, point, horizontal = false) {
    // A new grab frees any position drives on this mechanism. In particular,
    // a previously inspected wheel must be able to roll again.
    for (const part of drives.keys()) if (part.root === b.root) disengage(part)
    pulse = null
    drag = {
      b,
      local: point.clone().sub(pos(b)).applyQuaternion(rot(b).invert()),
      target: point.clone(),
      point: point.clone(),
      force: new V(),
      horizontal,
    }
    return drag
  }
  function release() {
    drag = null
    data.xfrc_applied.fill(0)
  }
  function push(b, direction) {
    if (!b?.kg || drag) return
    pulse = { b, force: direction.clone().multiplyScalar(b.mass), duration: 0.12 }
  }
  const velocity = new V(),
    arm = new V(),
    torque = new V(),
    tmp = new V(),
    orientation = new Quaternion()
  function applyGrab() {
    const { b, point, local, force, target, horizontal } = drag
    point.copy(local).applyQuaternion(rot(b, orientation)).add(pos(b, tmp))
    // cvel is a spatial velocity expressed about the root subtree COM.
    // The picked point moves with both the translation and the spin of the body.
    const c = data.cvel,
      i = 6 * b.id
    arm.copy(point).sub(tmp.fromArray(data.subtree_com, 3 * model.body_rootid[b.id]))
    velocity
      .fromArray(c, i)
      .cross(arm)
      .add(tmp.fromArray(c, i + 3))
    const small = b.joint && /Wheel|Fork|Jaw|OvenTimer|OvenRelease/.test(b.name)
    const gain = small ? 44 : b.joint && !b.joint.spin ? 28 : b.loose ? 23 : 15
    const omega = gain * Math.sqrt(strength)
    const mass = small ? Math.max(b.kg, b.bearing ? 0.62 : 0.36) : b.mass
    force
      .subVectors(target, point)
      .multiplyScalar(omega * omega)
      .addScaledVector(velocity, -1.65 * omega)
    if (horizontal) force.z = 0
    // Keep the default horizontal pull below the tipping moment of the
    // high-backed seats. Off-centre grabs and stronger pulls can still tip them.
    const rolling = /^(Near|DeskSeat)_/.test(b.name)
    const cap =
      (small
        ? 54
        : horizontal && rolling
          ? 6
          : horizontal && b.name === 'MobileBase'
            ? 4.5
            : b.joint
              ? 31
              : b.loose
                ? 39
                : horizontal
                  ? 11
                  : 19) * strength
    force.clampLength(0, cap).multiplyScalar(mass)
    // Equivalent to applying the force at the actual mesh hit, not at the COM.
    torque.crossVectors(arm.copy(point).sub(com(b, tmp)), force)
    const f = data.xfrc_applied
    force.toArray(f, i)
    torque.toArray(f, i + 3)
  }
  function step() {
    mj.mj_step1(model, data)
    data.qfrc_applied.fill(0)
    data.xfrc_applied.fill(0)
    // Saturate the original passive USD drive separately from external inputs.
    const passive = data.qfrc_passive,
      applied = data.qfrc_applied
    for (const b of limited) {
      const f = passive[b.vi],
        cap = b.joint.maxForce
      if (Math.abs(f) > cap) applied[b.vi] = Math.sign(f) * cap - f
    }
    for (const [b, goal] of drives) actuate(b, goal)
    if (drag) applyGrab()
    if (pulse) {
      pulse.force.toArray(data.xfrc_applied, 6 * pulse.b.id)
      pulse.duration -= dt
      if (pulse.duration <= 0) pulse = null
    }
    mj.mj_step2(model, data)
  }
  reset()
  return {
    model,
    data,
    dt,
    moving,
    step,
    reset,
    pos,
    rot,
    com,
    axis,
    amount,
    move,
    grab,
    release,
    push,
    setStrength(v) {
      strength = clamp(v, 0.35, 2.5)
    },
    command,
    disengage,
    get drag() {
      return drag
    },
    dispose() {
      data.delete()
      model.delete()
    },
  }
}
