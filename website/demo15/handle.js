// Locations chosen in the undeformed sewing pattern. A repeat action
// grabs the same material coordinate, wherever it has landed since.
const grips = {
  Throw: [[-0.81, -2.014, 0.277], [-0.245, -0.095, 0.416], [-0.86, -1, 0.53], 1.79],
  Folded_sheet: [[0.504, -0.939, 0.491], [0.105, -0.058, 0.348], [0.63, -1, 0.79], 1.99],
  Knit_throw: [[-0.173, -0.912, 0.262], [-0.136, -0.185, 0.322], [-0.46, -1, 0.36], 1.26],
  Merino: [[-0.458, -2.336, 0.206], [-0.093, -0.253, 0.469], [-0.76, -1, 0.42], 1.65],
  Quilt: [[0.885, -2.126, 0.171], [0.29, -0.096, 0.434], [0.79, -1, 0.5], 2.11],
  Turn_down: [[0.473, -0.949, 0.563], [0.088, -0.039, 0.316], [0.21, -1, 1.04], 1.72],
  Velour_quilt: [[-0.987, -2.239, 0.239], [-0.315, -0.13, 0.472], [-0.97, -1, 0.51], 2.17],
  Top_sheet: [[0.546, -1.658, 0.541], [0.085, -0.062, 0.353], [0.41, -1, 1.06], 1.91],
  Coverlet: [[-0.624, -2.062, 0.544], [-0.047, -0.037, 0.395], [-0.38, -1, 0.83], 1.91],
}
const clamp = (v, a, b) => Math.max(a, Math.min(b, v))
export function clothControl(fabric) {
  if (!fabric) return null
  let auto = null,
    elapsed = 0
  function aim(s) {
    const a = grips[s.name][0],
      x = s.rest
    let best = Infinity,
      k = 0
    for (let i = 0; i < x.length; i += 3) {
      const d = (x[i] - a[0]) ** 2 + (x[i + 1] - a[1]) ** 2 + (x[i + 2] - a[2]) ** 2
      if (d < best) {
        best = d
        k = i
      }
    }
    return Array.from(s.x.subarray(k, k + 3))
  }
  function release() {
    if (fabric.hand) fabric.release()
    auto = null
  }
  function toggle(name) {
    if (auto) {
      release()
      return
    }
    const s = fabric.byName.get(name)
    if (!s) return
    release()
    const loc = aim(s)
    fabric.grab(name, loc)
    auto = grips[name][1].slice()
    auto[2] += clamp((grips[name][0][2] - loc[2]) * 0.7, 0, 0.235)
    elapsed = 0
  }
  function grab(name, point) {
    release()
    fabric.grab(name, point.toArray())
    // Initial separation makes a press visible before the first drag event.
    fabric.move(0, 0, 0.031)
  }
  function move(d, shift, eye, dy) {
    const h = fabric.hand
    if (!h) return
    let x = d.x,
      y = d.y,
      z = d.z
    if (shift) z = 0.048
    else {
      // In an oblique camera the screen plane points into the mattress.
      // Convert the upward part to height, leaving the lateral drag free.
      z += 0.031
      if (eye.z < -0.18 && dy > 0) {
        const tilt = -eye.z,
          horizon = Math.sqrt(Math.max(0.0001, 1 - tilt * tilt))
        const lift = clamp((tilt - 0.18) * 3.55, 0, 1) * clamp((0.98 - tilt) * 4.8, 0, 1)
        // Subtract most of the camera's forward component instead of
        // pushing the lifted fold towards the headboard. In plan view
        // preserve panning along the bed, with room to clear the surface.
        const flat = (dy * lift * 0.86 * tilt) / horizon
        x -= eye.x * flat
        y -= eye.y * flat
        z += dy * ((1 - horizon) * lift * 0.77 + 0.19 * clamp((tilt - 0.8) * 5, 0, 1))
      }
      // Let a pinch on the hanging skirt travel around the edge.
      const start = h.at
      const deck = fabric.boxes[0],
        top = deck[2] + deck[5]
      if (start[2] < top + 0.031) {
        const up = clamp(z / 0.31, 0, 1) * clamp((top + 0.097 - start[2]) / 0.22, 0, 1)
        if (start[1] < deck[1] - deck[4] + 0.045) y -= 0.116 * up
        if (Math.abs(start[0] - deck[0]) > deck[3] - 0.034) x += Math.sign(start[0] - deck[0]) * 0.122 * up
      }
    }
    fabric.move(x, y, z)
  }
  function focus(name, direction, center) {
    const s = fabric.byName.get(name)
    const [, , front, dist] = grips[name]
    const h = aim(s)
    direction.fromArray(front)
    center.lerp(
      { x: h[0], y: h[1], z: h[2] },
      s.role === 'duvet' ? 0.81 : s.role === 'bedspread' ? 0.55 : 0.35
    )
    if (s.role === 'duvet') center.z += 0.029
    return dist
  }
  function update(dt) {
    // Keep long render frames from causing a cascade of late solver frames.
    // Clamp the hand and fabric clocks together, retaining a 150 Hz step.
    dt = Math.min(dt, fabric.heavy ? 3 / 150 : 0.06)
    if (auto) {
      elapsed += Math.min(dt, 0.07)
      const u = clamp(elapsed / 0.74, 0, 1)
      const t = u * u * (3 - 2 * u)
      const bow = Math.sin(Math.PI * t)
      fabric.move(auto[0] * (t + 0.18 * bow), auto[1] * (t + 0.18 * bow), auto[2] * t)
    }
    return fabric.step(dt)
  }
  function status() {
    const hand = fabric.hand
    return {
      lift: hand ? hand.s.name : null,
      auto: !!auto,
      height: hand ? Math.round((hand.s.x[hand.index + 2] - hand.start[2]) * 100) : 0,
    }
  }
  return {
    toggle,
    grab,
    move,
    focus,
    release,
    update,
    status,
    get inHand() {
      return fabric.hand?.s.name
    },
    locate(point) {
      const h = fabric.hand
      if (!h) return false
      point.fromArray(h.s.x, h.index)
      return true
    },
    sync: fabric.sync,
    reset() {
      release()
      fabric.reset()
    },
  }
}
