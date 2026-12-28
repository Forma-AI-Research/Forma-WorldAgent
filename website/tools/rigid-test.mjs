// Exercise exactly the packaged model and live browser controller in Node.
import { createHash } from 'node:crypto'
import fs from 'node:fs'
import { gunzipSync } from 'node:zlib'
import assert from 'node:assert/strict'
import { fileURLToPath } from 'node:url'
import { Vector3, Group } from 'three'
const root = new URL('../', import.meta.url)
const host = new URL('node_modules/', root)
const read = (s) => fs.readFileSync(new URL(s, root), 'utf8')
const mod = read('demo15/dynamics.js')
  .replace("'@mujoco/mujoco'", "'" + new URL('@mujoco/mujoco/mujoco.js', host).href + "'")
  .replace(
    "import wasm from '@mujoco/mujoco/mujoco.wasm?url'",
    'const wasm=' + JSON.stringify(fileURLToPath(new URL('@mujoco/mujoco/mujoco.wasm', host))),
  )
  .replace("'three'", "'" + new URL('three/build/three.module.js', host).href + "'")
const { makeSimulation, loadEngine } = await import(
  'data:text/javascript;base64,' + Buffer.from(mod).toString('base64')
)
const mj = await loadEngine()
const results = []
for (const room of JSON.parse(read('demo15/rooms.json'))) {
  if (process.argv[2] && !process.argv.slice(2).includes(room.id)) continue
  const file = new URL('public/demo15/' + room.id + '/room.d15', root)
  const files = ['input.webp', 'cycles.webp', 'rtx.webp', 'top.webp', 'angle.webp', 'thumb.webp', 'room.d15']
  const hash = createHash('sha1')
  for (const name of files) hash.update(fs.readFileSync(new URL(name, file)))
  assert.equal(hash.digest('hex').slice(0, 9), room.version, room.id + ' snapshot mismatch')
  const raw = gunzipSync(fs.readFileSync(file))
  const p = JSON.parse(raw.toString('utf8', 4, 4 + raw.readUInt32LE(0)))
  assert.ok([2, 4, 5, 6].includes(p.format))
  assert.equal(p.id, room.id)
  const flexible = new Set(Object.keys(p.flex ?? {}))
  assert.equal(flexible.size, room.flex)
  assert.equal(p.bodies.filter((b) => b.kg > 0 && !flexible.has(b.name)).length, room.bodies)
  assert.deepEqual(new Set(p.geometry.map((g) => g.flex).filter(Boolean)), flexible)
  assert.equal(p.actions.some((a) => a.name === 'Press'), room.pressure)
  for (const lift of room.lifts) assert.ok(p.actions.some((a) => a.name === lift))
  assert.ok(p.actions.some((a) => a.name === room.first))
  for (const b of p.bodies) b.node = new Group()
  const sim = makeSimulation(mj, p)
  sim.sync()
  for (const b of p.bodies)
    if (b.kg)
      assert.ok(
        b.node.position.distanceTo(new Vector3(...b.p)) < 0.00001,
        room.id + ' ' + b.name + ' coordinate mismatch',
      )
  const b = sim.byName.get(
    room.first === 'Break' ? 'Patio_handle' : room.first === 'Workcell' ? 'Axis2_shoulder' : room.first,
  )
  let now = 20
  function advance(n) {
    for (let i = 0; i < n; i++) {
      sim.tick(now)
      now += 7.5
    }
    sim.sync()
  }
  advance(21)
  const init = sim.readValue(b)
  const goal = b.open
  sim.target(b, goal)
  advance(365)
  const hit = sim.readValue(b)
  sim.target(b, 0)
  advance(361)
  const back = sim.readValue(b)
  const ratio = (hit - init) / (goal - init)
  const free = p.bodies.find((b) => b.kg && !b.joint && b.kg < 1.6) ?? p.bodies.find((b) => b.kg && !b.joint)
  const start = free.node.position.clone()
  sim.kick(free, new Vector3(0, 0, 1))
  advance(19)
  const lift = free.node.position.distanceTo(start)
  console.log(
    room.id,
    b.name,
    'ratio',
    ratio.toFixed(3),
    'residual',
    (back / b.unit).toFixed(4),
    'impulse',
    free.name,
    lift.toFixed(5),
  )
  results.push({ id: room.id, name: b.name, init, goal, hit, back, ratio, impulse: free.name, travel: lift })
  sim.destroy()
}
assert(results.every((t) => t.travel > 0))
assert(results.every((t) => Math.abs(1 - t.ratio) < 0.096))
