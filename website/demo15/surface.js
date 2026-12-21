// Triangle proximity for stacked covers. The tree is built once on the
// original topology. Refit its boxes each substep so it follows a hanging
// edge or an upside-down fold just as well as a horizontal surface.
const clamp = (x, a, b) => Math.min(b, Math.max(a, x))
function tree(d) {
  const { tri, rest: x, rad } = d
  const centers = []
  for (let i = 0; i < tri.length; i += 3) {
    const a = tri[i] * 3,
      b = tri[i + 1] * 3,
      c = tri[i + 2] * 3
    centers.push([x[a] + x[b] + x[c], x[a + 1] + x[b + 1] + x[c + 1], x[a + 2] + x[b + 2] + x[c + 2], i])
  }
  const begin = [],
    end = [],
    skip = [],
    radius = [],
    order = []
  function split(items) {
    const j = begin.length
    let x0 = Infinity,
      y0 = x0,
      z0 = x0,
      x1 = -x0,
      y1 = x1,
      z1 = x1,
      r = 0
    for (const [x, y, z, i] of items) {
      x0 = Math.min(x0, x)
      x1 = Math.max(x1, x)
      y0 = Math.min(y0, y)
      y1 = Math.max(y1, y)
      z0 = Math.min(z0, z)
      z1 = Math.max(z1, z)
      r = Math.max(r, rad[tri[i]], rad[tri[i + 1]], rad[tri[i + 2]])
    }
    radius.push(r)
    begin.push(order.length)
    if (items.length > 7) {
      const u = x1 - x0,
        v = y1 - y0,
        w = z1 - z0
      const q = u > v ? (u > w ? 0 : 2) : v > w ? 1 : 2
      items.sort((a, b) => a[q] - b[q])
      const t = items.length >> 1
      end.push(-1)
      split(items.slice(0, t))
      split(items.slice(t))
    } else {
      for (const row of items) order.push(row[3])
      end.push(order.length)
    }
    skip[j] = begin.length
  }
  split(centers)
  return {
    bounds: new Float32Array(begin.length * 6),
    radius: new Float32Array(radius),
    begin: new Int32Array(begin),
    end: new Int32Array(end),
    skip: new Int32Array(skip),
    order: new Int32Array(order),
    refit: -1,
  }
}
function update(d, t) {
  const { tri, x } = d
  const { begin, end, bounds: p, skip, order } = t
  for (let k = begin.length - 1; k >= 0; k--) {
    const o = k * 6
    if (end[k] < 0) {
      const a = o + 6,
        b = skip[k + 1] * 6
      p[o] = Math.min(p[a], p[b])
      p[o + 1] = Math.min(p[a + 1], p[b + 1])
      p[o + 2] = Math.min(p[a + 2], p[b + 2])
      p[o + 3] = Math.max(p[a + 3], p[b + 3])
      p[o + 4] = Math.max(p[a + 4], p[b + 4])
      p[o + 5] = Math.max(p[a + 5], p[b + 5])
    } else {
      let x0 = Infinity,
        y0 = x0,
        z0 = x0,
        x1 = -x0,
        y1 = x1,
        z1 = x1
      for (let u = begin[k]; u < end[k]; u++) {
        const id = order[u]
        for (let l = id; l < id + 3; l++) {
          const a = tri[l] * 3
          x0 = Math.min(x0, x[a])
          y0 = Math.min(y0, x[a + 1])
          z0 = Math.min(z0, x[a + 2])
          x1 = Math.max(x1, x[a])
          y1 = Math.max(y1, x[a + 1])
          z1 = Math.max(z1, x[a + 2])
        }
      }
      p[o] = x0
      p[o + 1] = y0
      p[o + 2] = z0
      p[o + 3] = x1
      p[o + 4] = y1
      p[o + 5] = z1
    }
  }
  t.refit = d.ticks
}

// Find the closest admissible point on a lower layer for each upper node.
// Traverse in a consistent order and use the original triangle id for ties.
export function layers(s, d, pair) {
  const { x, rad } = s
  const y = d.x,
    tri = d.tri
  const target = pair.surface
  const dist = pair.squared
  const pad =
    s.role === 'wool_throw' ? 0.016 : s.role === 'turned_sheet' ? 0.014 : d.role === 'duvet' ? 0.007 : 0.0145
  const t = d.bvh ?? (d.bvh = tree(d))
  if (t.refit !== d.ticks) update(d, t)
  const { begin, end, skip, bounds: p, radius, order } = t
  for (let j = 0, i = 0; j < s.n; j++, i += 3) {
    const X = x[i],
      Y = x[i + 1],
      Z = x[i + 2]
    let closest = 1e5,
      hit = 1e9
    const allowance = rad[j] + pad + 0.020001
    for (let k = 0; k < begin.length;) {
      const a0 = k * 6
      const dx0 = Math.max(0, p[a0] - X, X - p[a0 + 3])
      const dy0 = Math.max(0, p[a0 + 1] - Y, Y - p[a0 + 4])
      const dz0 = Math.max(0, p[a0 + 2] - Z, Z - p[a0 + 5])
      const ds = dx0 * dx0 + dy0 * dy0 + dz0 * dz0
      const r0 = radius[k] + allowance
      if (ds > closest + 1e-12 || ds > r0 * r0) {
        k = skip[k]
        continue
      }
      if (end[k] >= 0)
        for (let h = begin[k]; h < end[k]; h++) {
          const z = order[h]
          const a = tri[z] * 3,
            b = tri[z + 1] * 3,
            c = tri[z + 2] * 3
          const ax = y[a],
            ay = y[a + 1],
            az = y[a + 2],
            bx = y[b],
            by = y[b + 1],
            bz = y[b + 2],
            cx = y[c],
            cy = y[c + 1],
            cz = y[c + 2]
          const ux = bx - ax,
            uy = by - ay,
            uz = bz - az,
            vx = cx - ax,
            vy = cy - ay,
            vz = cz - az
          const U = ux * ux + uy * uy + uz * uz,
            V = vx * vx + vy * vy + vz * vz,
            W = ux * vx + uy * vy + uz * vz
          const den = U * V - W * W
          if (den < 1e-14) continue
          const dx = X - ax,
            dy = Y - ay,
            dz = Z - az
          const A = dx * ux + dy * uy + dz * uz,
            B = dx * vx + dy * vy + dz * vz
          let u = (V * A - W * B) / den,
            v = (U * B - W * A) / den
          if (u < 0 || v < 0 || u + v > 1) {
            if (u < 0) {
              v = clamp(B / V, 0, 1)
              u = 0
            } else if (v < 0) {
              u = clamp(A / U, 0, 1)
              v = 0
            } else {
              u = clamp((A - B - W + V) / (U + V - 2 * W), 0, 1)
              v = 1 - u
            }
          }
          const nx = dx - u * ux - v * vx,
            ny = dy - u * uy - v * vy,
            nz = dz - u * uz - v * vz
          const l2 = nx * nx + ny * ny + nz * nz
          if (l2 > closest || (l2 === closest && z >= hit)) continue
          const gap = d.rad[a / 3] * (1 - u - v) + d.rad[b / 3] * u + d.rad[c / 3] * v + rad[j] + pad
          if (l2 > (gap + 0.02) ** 2) continue
          const inv = 1 / Math.sqrt(l2 + 1e-14)
          const off = j * 7
          target[off] = ax + u * ux + v * vx
          target[off + 1] = ay + u * uy + v * vy
          target[off + 2] = az + u * uz + v * vz
          target[off + 3] = nx * inv
          target[off + 4] = ny * inv
          target[off + 5] = nz * inv
          target[off + 6] = gap
          closest = l2
          hit = z
        }
      k++
    }
    dist[j] = closest
  }
}
