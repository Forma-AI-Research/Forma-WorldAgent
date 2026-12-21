import { Quaternion, Vector3, Matrix3 } from 'three'

export const dt = 1 / 240
const deg = Math.PI / 180
const vec = (a) => a.join(' ')
const quat = (q) => vec([q.w, q.x, q.y, q.z])

// The two smaller room exports predate the body0 field.
function parentKey(b) {
  if (!b.joint) return
  if (b.joint.parent) return b.joint.parent
  if (b.name.startsWith('drawerCab_drawer')) return 'drawerCab_steelCab'
  if (b.name.startsWith('icebox_')) return 'icebox_fridge'
  if (b.name === 'workbench_boxLid') return 'workbench_toolbox'
  if (b.name === 'stool_seatYaw') return 'stool_shopStool'
  if (b.name.startsWith('window_')) return 'window_winFrame'
  if (b.name.startsWith('sash_')) return 'sash_sashTracks'
  if (b.name.startsWith('sinkRun_')) return 'sinkRun_sinkCab'
}

function volume(box) {
  const [x, y, z] = box.s
  return x * y * z * (box.cylinder ? Math.PI / 4 : 1)
}

// USD supplies selected COMs but no principal inertias. For those bodies sum
// rotated shape tensors around the authored COM using the parallel axis theorem.
// For the rest MuJoCo infers both from the same volume-weighted geometry.
function inertial(b, density) {
  if (!b.com) return ''
  const sum = [0, 0, 0, 0, 0, 0]
  for (const box of b.boxes) {
    const [x, y, z] = box.s,
      mass = density * volume(box)
    const diag = box.cylinder
      ? [(0.75 * x * x + z * z) / 12, (0.75 * x * x + z * z) / 12, (x * x) / 8]
      : [(y * y + z * z) / 12, (x * x + z * z) / 12, (x * x + y * y) / 12]
    const rotation = new Quaternion(...box.q).normalize()
    const tensor = new Matrix3().set(0, 0, 0, 0, 0, 0, 0, 0, 0)
    for (let i = 0; i < 3; i++) {
      const dir = new Vector3().setComponent(i, 1).applyQuaternion(rotation).toArray()
      for (let j = 0; j < 9; j++) tensor.elements[j] += diag[i] * dir[j % 3] * dir[Math.floor(j / 3)]
    }
    const m = tensor.elements
    const [a, c, d] = box.p.map((v, i) => v - b.com[i])
    const values = [
      m[0] + c * c + d * d,
      m[4] + a * a + d * d,
      m[8] + a * a + c * c,
      m[3] - a * c,
      m[6] - a * d,
      m[7] - c * d,
    ]
    values.forEach((v, i) => (sum[i] += mass * v))
  }
  return '<inertial pos="' + vec(b.com) + '" mass="' + b.kg + '" fullinertia="' + vec(sum) + '"/>'
}

function joint(b) {
  const j = b.joint
  if (!j) return b.kg ? '<freejoint/>' : ''
  const unit = j.slide ? 1 : deg
  b.range = (j.hi || j.lo) * unit
  b.min = j.lo < 0 && j.hi > 0 ? j.lo / j.hi : 0
  b.spring = (j.stiffness ?? 0) / unit
  b.rest = (j.targetPosition ?? 0) * unit
  b.damping = j.damping !== undefined ? j.damping / unit : j.slide ? 14 : j.spin ? 0.15 : 0.85
  const range = j.spin
    ? ' limited="false"'
    : ' limited="true" range="' + vec([j.lo * unit, j.hi * unit]) + '"'
  return (
    '<joint type="' +
    (j.slide ? 'slide' : 'hinge') +
    '" axis="' +
    vec(j.axis) +
    '" ' +
    range +
    ' damping="' +
    b.damping +
    '" stiffness="' +
    b.spring +
    '" springref="' +
    b.rest +
    '"/>'
  )
}

function body(b, ordered) {
  ordered.push(b)
  const p = new Vector3(...b.p),
    q = new Quaternion(...b.q).normalize()
  if (b.parent) {
    const inv = new Quaternion(...b.parent.q).normalize().invert()
    p.sub(new Vector3(...b.parent.p)).applyQuaternion(inv)
    q.premultiply(inv)
  }
  const density = b.kg / b.boxes.reduce((v, box) => v + volume(box), 0)
  const geoms = b.boxes.map((box) => {
    const [x, y, z] = box.s.map((v) => v / 2)
    const shape = box.cylinder ? 'cylinder" size="' + vec([x, z]) : 'box" size="' + vec([x, y, z])
    return (
      '<geom type="' +
      shape +
      '" pos="' +
      vec(box.p) +
      '" quat="' +
      quat(new Quaternion(...box.q)) +
      '" density="' +
      density +
      '" friction="' +
      (b.friction ?? 0.55) +
      ' .002 .0001" margin="' +
      (b.margin ?? 0.0001) +
      '"/>'
    )
  })
  // The older kitchen has a counterbalanced double-hung window.
  const balance = b.name.startsWith('sash_') && b.joint ? ' gravcomp="1"' : ''
  return (
    '<body name="' +
    b.name +
    '" pos="' +
    vec(p.toArray()) +
    '" quat="' +
    quat(q) +
    '"' +
    balance +
    '>' +
    joint(b) +
    inertial(b, density) +
    geoms.join('') +
    b.parts.map((child) => body(child, ordered)).join('') +
    '</body>'
  )
}

export function sceneXML(objects) {
  const bodies = Object.values(objects)
  for (const [name, b] of Object.entries(objects)) {
    b.name = name
    b.parent = objects[parentKey(b)]
    b.parts = []
    if (b.joint && !b.parent) throw Error('Missing joint parent for ' + name)
  }
  for (const b of bodies) b.parent?.parts.push(b)
  for (const b of bodies) {
    b.root = b
    while (b.root.parent) b.root = b.root.parent
    b.base = b.kg > 0 && !b.joint && (!!b.parts.length || ['ValetStand', 'Daybed', 'Dock'].includes(b.name))
    b.loose = b.kg > 0 && !b.joint && !b.base
    b.kind = b.base
      ? 'Assembly'
      : b.loose
        ? 'Free body'
        : b.joint?.spin
          ? 'Swivel'
          : b.joint?.slide
            ? 'Prismatic'
            : b.joint
              ? 'Revolute'
              : 'Static'
  }
  const ordered = []
  const world = bodies
    .filter((b) => !b.parent)
    .map((b) => body(b, ordered))
    .join('')
  // Parent-child contacts are disabled by default in MuJoCo except when the
  // parent is fixed. Exclude those explicitly, as in the original joint specs.
  const exclude = bodies
    .filter((b) => b.parent && !b.parent.kg)
    .map((b) => '<exclude body1="' + b.name + '" body2="' + b.parent.name + '"/>')
  const xml =
    '<mujoco><compiler angle="radian" autolimits="true" alignfree="false"/>' +
    '<option timestep="' +
    dt +
    '" gravity="0 0 -9.81" integrator="implicitfast" cone="elliptic" solver="Newton" iterations="12" tolerance="0.000001" impratio="5"/>' +
    '<default><geom solref=".009 1" solimp=".94 .98 .001"/><joint solreflimit=".009 1" solimplimit=".96 .99 .001"/></default>' +
    '<worldbody>' +
    world +
    '</worldbody><contact>' +
    exclude.join('') +
    '</contact></mujoco>'
  return { xml, ordered }
}
