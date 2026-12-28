import { layers } from './surface.js'
// A local fabric solver in metres, seconds and kilograms. Coordinates are
// measured in a shared room frame. The support volumes move with the rigid
// simulation. No grab is ever applied at the object's centre of mass.
const clamp = (x, a, b) => Math.min(b, Math.max(a, x))
const len = (x, y, z) => Math.sqrt(x * x + y * y + z * z)
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
const sub = (a, i, b, j) => [a[i] - b[j], a[i + 1] - b[j + 1], a[i + 2] - b[j + 2]]
const norm = (v) => Math.sqrt(dot(v, v))
const array = (n) => new Float32Array(n)
const PHYS = 150,
  H = 1 / PHYS
const passes = 6
const parameters = {
  // effective bend, elastic compliance, drag, pinch radius, friction
  wool_throw: [0.19, 0.000014, 2.25, 0.059, 1.88],
  knit_throw: [0.16, 0.00002, 2.4, 0.045, 1.71],
  coverlet: [0.355, 0.000012, 2.25, 0.067, 1.56],
  sheet: [0.21, 0.000008, 2.3, 0.061, 1.58],
  bedspread: [0.265, 0.000009, 2.25, 0.068, 1.62],
  turned_sheet: [0.405, 0.000012, 2.34, 0.07, 1.39],
  duvet: [0.51, 0.000005, 2.85, 0.094, 1.53],
}

export async function loadPattern(id) {
  const imports = {
    E1: () => import('./cut-E1.js'),
    E2: () => import('./cut-E2.js'),
    M1: () => import('./cut-M1.js'),
    C1: () => import('./cut-C1.js'),
  }
  if (!imports[id]) return null
  const { pieces, data } = await imports[id]()
  const compressed = Uint8Array.from(atob(data), (s) => s.charCodeAt(0))
  const raw = await new Response(
    new Blob([compressed]).stream().pipeThrough(new DecompressionStream('gzip'))
  ).arrayBuffer()
  let pos = 0
  function read(type, count) {
    pos = (pos + 3) & ~3
    const a = new type(raw, pos, count)
    pos += a.byteLength
    return a
  }
  const values = pieces.map(([name, n, nf, parts]) => ({
    name,
    n,
    rest: read(Float32Array, n * 3),
    rad: read(Float32Array, n),
    tri: read(Uint16Array, nf * 3),
    binding: parts.map((m) => ({ ids: read(Uint16Array, m * 4), weights: read(Uint8Array, m * 4) })),
  }))
  if (pos !== raw.byteLength) throw Error('Incomplete fabric pattern')
  return values
}

function normals(x, tri, out) {
  out.fill(0)
  for (let i = 0; i < tri.length; i += 3) {
    const a = tri[i] * 3,
      b = tri[i + 1] * 3,
      c = tri[i + 2] * 3
    const ax = x[b] - x[a],
      ay = x[b + 1] - x[a + 1],
      az = x[b + 2] - x[a + 2]
    const bx = x[c] - x[a],
      by = x[c + 1] - x[a + 1],
      bz = x[c + 2] - x[a + 2]
    const u = ay * bz - az * by,
      v = az * bx - ax * bz,
      w = ax * by - ay * bx
    out[a] += u
    out[a + 1] += v
    out[a + 2] += w
    out[b] += u
    out[b + 1] += v
    out[b + 2] += w
    out[c] += u
    out[c + 1] += v
    out[c + 2] += w
  }
  for (let a = 0; a < out.length; a += 3) {
    const f = 1 / (len(out[a], out[a + 1], out[a + 2]) || 1)
    out[a] *= f
    out[a + 1] *= f
    out[a + 2] *= f
  }
}

function material(s) {
  const { rest: x, tri, n } = s
  const edges = new Map(),
    pairs = [],
    bend = [],
    faces = [],
    offsets = [],
    pull = [],
    tangent = [],
    maxLen = []
  for (let i = 0; i < n; i++) {
    tangent.push(-1)
    maxLen.push(-1)
  }
  const weights = new Float64Array(n)
  const opening = []
  const adjacency = Array.from({ length: n }, () => [])
  const nn = array(n * 3)
  normals(x, tri, nn)
  const distance = (i, j, k = 1) => {
    const d = norm(sub(x, i, x, j))
    if (d < 0.0001) return
    pairs.push(i, j)
    pull.push(d, k)
  }
  function edge(a, b, c) {
    if (a > b) {
      const z = b
      b = a
      a = z
    }
    const key = a * n + b
    const d = edges.get(key)
    if (d === undefined) {
      edges.set(key, c)
      adjacency[a].push(b)
      adjacency[b].push(a)
      distance(a * 3, b * 3)
      const val = norm(sub(x, a * 3, x, b * 3))
      if (val > maxLen[a]) {
        maxLen[a] = val
        tangent[a] = 3 * b
      }
      if (val > maxLen[b]) {
        maxLen[b] = val
        tangent[b] = 3 * a
      }
      return
    }
    const i = 3 * a,
      j = 3 * b,
      k = 3 * c,
      l = 3 * d
    const e = sub(x, j, x, i),
      p = sub(x, k, x, i),
      q = sub(x, l, x, i)
    const r2 = dot(e, e)
    const h1 = dot(e, p) / r2,
      h2 = dot(e, q) / r2
    const n1 = Math.sqrt(Math.max(0.000001, dot(p, p) - r2 * h1 * h1))
    const n2 = Math.sqrt(Math.max(0.000001, dot(q, q) - r2 * h2 * h2))
    // Discrete curvature from the two triangles sharing an edge.
    // Its signed rest value turns with the current normal, so a fold can
    // rotate freely instead of being tethered to the original camera pose.
    const wc = n2 / (n1 + n2),
      wd = 1 - wc,
      wb = -(wc * h1 + wd * h2),
      wa = -1 - wb
    if (Math.abs(wa) > 1.62 || Math.abs(wb) > 1.62) return
    let depth = 0
    for (let dim = 0; dim < 3; dim++)
      depth += (wb * e[dim] + wc * p[dim] + wd * q[dim]) * (nn[i + dim] + nn[j + dim]) * 0.5
    // Opposite cloth points set a minimum opening angle at a crease.
    // Give padded and quilted pieces a wider bend radius than loose wool.
    const limit =
      s.role === 'coverlet'
        ? 0.875
        : s.role === 'turned_sheet'
          ? 0.854
          : s.role === 'duvet'
            ? 0.797
            : s.role === 'sheet'
              ? 0.82
              : s.role === 'bedspread'
                ? s.name === 'Throw'
                  ? 0.911
                  : 0.809
                : 0.654
    const sep = norm(sub(x, k, x, l))
    opening.push(sep * limit)
    bend.push(i, j, k, l)
    offsets.push(wa, wb, wc, wd, depth, 1 / (wa * wa + wb * wb + wc * wc + wd * wd))
  }
  for (let i = 0; i < tri.length; i += 3) {
    const a = tri[i],
      b = tri[i + 1],
      c = tri[i + 2]
    edge(a, b, c)
    edge(b, c, a)
    edge(c, a, b)
    const p = sub(x, b * 3, x, a * 3),
      q = sub(x, c * 3, x, a * 3)
    const area = Math.sqrt(Math.max(0, dot(p, p) * dot(q, q) - dot(p, q) ** 2)) / 6
    weights[a] += area
    weights[b] += area
    weights[c] += area
  }
  // Sparse two-ring fibers tighten only in extension. They limit elongation
  // when a small pinch has to lift a long panel against gravity.
  const seen = new Set()
  for (let i = 0; i < n; i++)
    for (const j of adjacency[i])
      for (const k of adjacency[j]) {
        if (k <= i || seen.has(i * n + k)) continue
        const a = sub(x, i * 3, x, j * 3),
          b = sub(x, k * 3, x, j * 3)
        if (dot(a, b) > -0.94 * norm(a) * norm(b)) continue
        distance(i * 3, k * 3, -1)
        seen.add(i * n + k)
      }
  const avg = weights.reduce((a, b) => a + b) / n
  s.inv = array(n)
  for (let j = 0; j < n; j++) s.inv[j] = clamp(avg / (weights[j] || avg), 0.54, 1.8)
  s.adj = adjacency
  s.baseNormals = nn
  s.normal = nn.slice()
  s.tangent = new Uint32Array(tangent)
  s.edges = new Uint16Array(pairs)
  s.lengths = new Float32Array(pull)
  s.lambda = array(pairs.length >> 1)
  s.opening = new Float32Array(opening)
  s.hinges = new Uint16Array(bend)
  s.bendData = new Float32Array(offsets)
  s.massPerArea = s.mass / Math.max(1e-6, avg * n)
}

function fibers(s, r) {
  const { edges: e, x, lengths: d, inv, lambda } = s
  const alpha = s.setting[1] / (H * H)
  const rev = r & 1,
    step = rev ? -2 : 2
  const end = rev ? -2 : e.length
  for (let k = rev ? e.length - 2 : 0; k !== end; k += step) {
    const a = e[k],
      b = e[k + 1]
    const dx = x[a] - x[b],
      dy = x[a + 1] - x[b + 1],
      dz = x[a + 2] - x[b + 2]
    const l = len(dx, dy, dz),
      rest = d[k]
    if (l < 0.00001) continue
    const tension = d[k + 1] < 0
    if (tension && l < rest * 1.005) continue
    const ia = inv[a / 3],
      ib = inv[b / 3]
    const err = tension ? (l - rest * 1.005) * 0.78 : l - rest
    const k2 = k >> 1
    const dl = (err - alpha * lambda[k2]) / (ia + ib + alpha)
    lambda[k2] += dl
    const u = (ia * dl) / l,
      v = (ib * dl) / l
    x[a] -= u * dx
    x[a + 1] -= u * dy
    x[a + 2] -= u * dz
    x[b] += v * dx
    x[b + 1] += v * dy
    x[b + 2] += v * dz
  }
}

function bend(s) {
  const { hinges: e, bendData: p, x, normal: n, opening } = s
  const gain = s.setting[0]
  for (let k = 0, j = 0; k < e.length; k += 4, j += 6) {
    const a = e[k],
      b = e[k + 1],
      c = e[k + 2],
      d = e[k + 3]
    const min = opening[k >> 2]
    const u = x[d] - x[c],
      v = x[d + 1] - x[c + 1],
      w = x[d + 2] - x[c + 2]
    const gap = u * u + v * v + w * w
    if (gap < min * min && gap > 1e-11) {
      const f = 0.462 * (min / Math.sqrt(gap) - 1)
      x[d] += u * f
      x[d + 1] += v * f
      x[d + 2] += w * f
      x[c] -= u * f
      x[c + 1] -= v * f
      x[c + 2] -= w * f
    }
    const wa = p[j],
      wb = p[j + 1],
      wc = p[j + 2],
      wd = p[j + 3],
      offset = p[j + 4] * 0.5
    const f = p[j + 5] * gain
    for (let o = 0; o < 3; o++) {
      const da = a + o,
        db = b + o,
        dc = c + o,
        dd = d + o
      const g = (wa * x[da] + wb * x[db] + wc * x[dc] + wd * x[dd] - offset * (n[da] + n[db])) * f
      x[da] -= g * wa
      x[db] -= g * wb
      x[dc] -= g * wc
      x[dd] -= g * wd
    }
  }
}

// Signed distance to a rounded box. The closest face can change continuously
// from the top to a mattress side as the hem slides over its edge.
function boxContact(s, o, record) {
  const { x, rad, contact } = s
  const [cx, cy, cz, bx, by, bz, rr] = o
  // The upright face meets the bulky hem before the tucked lower
  // edge of the pillow meets the underlying duvet.
  const front = o.pillow && s.role === 'turned_sheet' ? 0.022 : 0
  const hx = bx - rr,
    hy = by + front - rr,
    hz = bz - rr
  const sx = bx + 0.082,
    sy = by + front + 0.082,
    sz = bz + 0.082
  for (let i = 0, k = 0; i < x.length; i += 3, k++) {
    const dx = x[i] - cx,
      dy = x[i + 1] - cy,
      dz = x[i + 2] - cz
    if (Math.abs(dx) > sx || Math.abs(dy) > sy || Math.abs(dz) > sz) continue
    const skirt = dz < bz - 0.04 || Math.abs(dx) > bx - 0.059 || Math.abs(dy) > by - 0.059
    const pad =
      s.role === 'duvet'
        ? skirt
          ? 0.016
          : 0.005
        : s.role === 'bedspread'
          ? skirt
            ? 0.014
            : s.name === 'Throw'
              ? 0.0115
              : 0.0055
          : s.role === 'knit_throw'
            ? 0.0069
            : 0.0046
    // The lower face of a pillow is a soft support. Avoid forcing the
    // filling of the duvet through the mattress underneath it.
    const gap = rad[k] + rr + (o.pillow && s.role === 'duvet' && dz < 0 ? -0.009 : pad)
    const a = Math.abs(dx) - hx,
      b = Math.abs(dy) - hy,
      c = Math.abs(dz) - hz
    if (a > gap || b > gap || c > gap) continue
    let u = Math.max(a, 0),
      v = Math.max(b, 0),
      w = Math.max(c, 0)
    const r2 = u * u + v * v + w * w
    if (r2 >= gap * gap) continue
    let depth
    if (r2 < 1e-12) {
      const top = Math.max(a, b, c)
      u = +(top === a)
      v = +(top === b && top !== a)
      w = +(top !== a && top !== b)
      depth = gap - top
    } else {
      const dist = Math.sqrt(r2)
      depth = gap - dist
      u /= dist
      v /= dist
      w /= dist
    }
    if (dx < 0) u = -u
    if (dy < 0) v = -v
    if (dz < 0) w = -w
    x[i] += depth * u
    x[i + 1] += depth * v
    x[i + 2] += depth * w
    if (record || w > 0.29) {
      contact[i] = u
      contact[i + 1] = v
      contact[i + 2] = w
    }
  }
}
function hardContacts(s, boxes, last) {
  for (let i = boxes.length - 1; i >= 0; i--) boxContact(s, boxes[i], last)
  const { x, rad, contact } = s
  for (let i = 2, j = 0; i < x.length; i += 3, j++) {
    const floor = rad[j] + s.floor
    if (x[i] < floor) {
      x[i] = floor
      contact[i - 2] = 0
      contact[i - 1] = 0
      contact[i] = 1
    }
  }
}

function advance(s, settle) {
  const { x, prev, vel, lambda, contact } = s
  prev.set(x)
  lambda.fill(0)
  contact.fill(0)
  const air = 1 - (s.setting[2] + 13 * settle) * H
  for (let a = 0; a < x.length; a += 3) {
    x[a] += vel[a] * H * air
    x[a + 1] += vel[a + 1] * H * air
    x[a + 2] += vel[a + 2] * H * air - 9.81 * H * H
  }
  normals(x, s.tri, s.normal)
}
function finish(s, free, settle) {
  const { x, prev, vel, contact } = s
  const cloth = s.role === 'turned_sheet' || s.role === 'sheet' || s.role === 'coverlet'
  const friction = s.setting[4] * (free && cloth ? 0.24 + 0.31 * settle : 1)
  let moving = 0
  for (let i = 0; i < x.length; i += 3) {
    let a = x[i] - prev[i],
      b = x[i + 1] - prev[i + 1],
      c = x[i + 2] - prev[i + 2]
    const u = contact[i],
      v = contact[i + 1],
      w = contact[i + 2]
    if (u || v || w) {
      const dep = a * u + b * v + c * w
      const ax = a - u * dep,
        ay = b - v * dep,
        az = c - w * dep
      const slip = len(ax, ay, az)
      const load = clamp(w + 0.12, 0, 1)
      const normalSpeed = Math.max(0, -vel[i] * u - vel[i + 1] * v - vel[i + 2] * w)
      const cap = friction * ((0.00116 + 0.00296 * load) * 90 * 90 * H * H + 0.77 * normalSpeed * H)
      const scale = slip < cap ? 1 : clamp((0.77 * cap) / (slip + 1e-8), 0.001, 0.92)
      a -= ax * scale
      b -= ay * scale
      c -= az * scale
      x[i] = prev[i] + a
      x[i + 1] = prev[i + 1] + b
      x[i + 2] = prev[i + 2] + c
    }
    const dd = a * a + b * b + c * c
    const f = PHYS * Math.min(1, 0.033 / Math.sqrt(dd + 1e-10))
    vel[i] = a * f
    vel[i + 1] = b * f
    vel[i + 2] = c * f
    moving += dd
  }
  // Dissipate high frequency relative motion without affecting translation.
  const e = s.edges
  const damp = s.role === 'knit_throw' ? 0.072 : 0.038
  for (let k = 0; k < e.length; k += 2) {
    if (s.lengths[k + 1] < 0) break
    const a = e[k],
      b = e[k + 1]
    for (let dim = 0; dim < 3; dim++) {
      const u = (vel[a + dim] - vel[b + dim]) * damp
      vel[a + dim] -= u
      vel[b + dim] += u
    }
  }
  s.speed = Math.sqrt(moving / s.n) * PHYS
}

// Uniform hash in the current, deformed frame. Even if a fold crosses the
// bed's edge, non-neighbouring particles can still meet one another.
const hash = (x, y, z) => ((x * 73856093) ^ (y * 19349663) ^ (z * 83492791)) & 16383
function bucket(s, scale) {
  const { x, heads, next } = s
  heads.fill(-1)
  for (let j = 0, a = 0; j < s.n; j++, a += 3) {
    const h = hash(Math.floor(x[a] * scale), Math.floor(x[a + 1] * scale), Math.floor(x[a + 2] * scale))
    next[j] = heads[h]
    heads[h] = j
  }
}
function pairs(s) {
  const { x, rest, heads, next } = s
  const close = s.sep,
    search = close + 0.01
  const scale = 1 / search
  bucket(s, scale)
  const cut = search * search,
    exclude = close * close * 0.55
  const out = s.pairs
  let count = 0
  for (let i = 0, a = 0; i < s.n; i++, a += 3) {
    const ax = x[a],
      ay = x[a + 1],
      az = x[a + 2]
    const u = Math.floor(ax * scale),
      v = Math.floor(ay * scale),
      w = Math.floor(az * scale)
    for (let p = u - 1; p <= u + 1; p++)
      for (let q = v - 1; q <= v + 1; q++)
        for (let r = w - 1; r <= w + 1; r++) {
          for (let j = heads[hash(p, q, r)]; j > i; j = next[j]) {
            const b = j * 3,
              dx = x[b] - ax,
              dy = x[b + 1] - ay,
              dz = x[b + 2] - az
            if (dx * dx + dy * dy + dz * dz > cut) continue
            const rx = rest[b] - rest[a],
              ry = rest[b + 1] - rest[a + 1],
              rz = rest[b + 2] - rest[a + 2]
            const rd = rx * rx + ry * ry + rz * rz
            if (rd < exclude) continue
            const limit = Math.min(close, 0.806 * Math.sqrt(rd))
            if (dx * dx + dy * dy + dz * dz > (limit + 0.009) ** 2) continue
            if (count + 2 < out.length) {
              s.limits[count >> 1] = limit
              out[count++] = a
              out[count++] = b
            }
          }
        }
  }
  s.pairEnd = count
}
function separate(s) {
  const { x, pairs: ids, limits } = s
  for (let i = 0; i < s.pairEnd; i += 2) {
    const a = ids[i],
      b = ids[i + 1],
      sep = limits[i >> 1]
    const u = x[b] - x[a],
      v = x[b + 1] - x[a + 1],
      w = x[b + 2] - x[a + 2]
    const d2 = u * u + v * v + w * w
    if (d2 >= sep * sep || d2 < 1e-13) continue
    const f = 0.45 * (sep / Math.sqrt(d2) - 1)
    x[a] -= u * f
    x[a + 1] -= v * f
    x[a + 2] -= w * f
    x[b] += u * f
    x[b + 1] += v * f
    x[b + 2] += w * f
  }
}

// The upper garment follows the surface under each particle. The contact
// planes are recomputed on deformed triangles, not the duvet's bounding box.
function cushion(s, pair, last) {
  const { x, contact } = s
  const { surface: t, squared } = pair
  for (let j = 0, a = 0, o = 0; j < s.n; j++, a += 3, o += 7) {
    if (squared[j] > 1) continue
    const u = t[o + 3],
      v = t[o + 4],
      w = t[o + 5]
    const shift = t[o + 6] - (x[a] - t[o]) * u - (x[a + 1] - t[o + 1]) * v - (x[a + 2] - t[o + 2]) * w
    if (shift <= 0) continue
    x[a] += shift * u
    x[a + 1] += shift * v
    x[a + 2] += shift * w
    if (last || w > 0.29) {
      contact[a] = u
      contact[a + 1] = v
      contact[a + 2] = w
    }
  }
}
function updateBounds(s) {
  const { x, low, high } = s
  low.fill(Infinity)
  high.fill(-Infinity)
  for (let i = 0; i < x.length; i += 3) {
    low[0] = Math.min(low[0], x[i])
    low[1] = Math.min(low[1], x[i + 1])
    low[2] = Math.min(low[2], x[i + 2])
    high[0] = Math.max(high[0], x[i])
    high[1] = Math.max(high[1], x[i + 1])
    high[2] = Math.max(high[2], x[i + 2])
  }
}

// Rotate each binding offset in a moving material frame. A quilt lining
// therefore rolls *with* its facing and stays thick when lifted sideways.
function frame(s, x, n, axes) {
  for (let j = 0, i = 0, l = 0; j < s.n; j++, i += 3, l += 9) {
    const t = s.tangent[j],
      dx = x[t] - x[i],
      dy = x[t + 1] - x[i + 1],
      dz = x[t + 2] - x[i + 2]
    const u = n[i],
      v = n[i + 1],
      w = n[i + 2],
      a = u * dx + v * dy + w * dz
    const p = dx - a * u,
      q = dy - a * v,
      r = dz - a * w,
      z = 1 / (len(p, q, r) || 1)
    axes[l] = p * z
    axes[l + 1] = q * z
    axes[l + 2] = r * z
    axes[l + 3] = (v * r - w * q) * z
    axes[l + 4] = (w * p - u * r) * z
    axes[l + 5] = (u * q - v * p) * z
    axes[l + 6] = u
    axes[l + 7] = v
    axes[l + 8] = w
  }
}
function makeSkin(s) {
  const { rest, origin } = s
  const axes = array(s.n * 9)
  frame(s, rest, s.baseNormals, axes)
  s.axes = axes
  s.rot = array(s.n * 9)
  s.temp = array(axes.length)
  s.puff = array(s.n)
  s.smooth = array(s.n)
  s.display = array(s.n * 3)
  for (let b = 0; b < s.pieces.length; b++) {
    const g = s.pieces[b],
      binding = s.binding[b]
    if (!binding || binding.ids.length !== g.v * 4) throw Error('Skin and pattern differ for ' + s.name)
    const { ids, weights } = binding
    const delta = (binding.delta = array(3 * g.v))
    for (let v = 0, i = 0; v < g.v; v++, i += 3) {
      let dx = g.base[i] + origin[0],
        dy = g.base[i + 1] + origin[1],
        dz = g.base[i + 2] + origin[2]
      for (let j = v * 4; j < v * 4 + 4; j++) {
        const a = ids[j] * 3,
          f = weights[j] / 255
        dx -= rest[a] * f
        dy -= rest[a + 1] * f
        dz -= rest[a + 2] * f
      }
      delta[i] = dx
      delta[i + 1] = dy
      delta[i + 2] = dz
    }
  }
}

// At a tight bend the inner layer slides and the batting compresses.
// The relative rotation of adjacent material frames estimates curvature
// independently of how far the whole blanket has translated or turned.
function compress(s) {
  const { rot, edges, lengths, rad, display: x, puff, smooth } = s
  const relief = s.name === 'Throw' ? 0.0275 : s.thick * 0.67
  puff.fill(1)
  for (let k = 0; k < edges.length && lengths[k + 1] > 0; k += 2) {
    const a = edges[k],
      b = edges[k + 1],
      i = a * 3,
      j = b * 3
    let twist = 0
    for (let u = 0; u < 9; u++) {
      const d = rot[i + u] - rot[j + u]
      twist += d * d
    }
    const radius = Math.max(rad[a / 3], rad[b / 3], relief, 0.013)
    const d2 = (x[a] - x[b]) ** 2 + (x[a + 1] - x[b + 1]) ** 2 + (x[a + 2] - x[b + 2]) ** 2
    const slope = Math.sqrt((0.5 * twist) / (d2 + 1e-10)) * radius
    if (slope <= 0.163) continue
    const f = Math.max(0.18, 1 / (1 + 8.9 * (slope - 0.163) * (slope - 0.163)))
    puff[a / 3] = Math.min(f, puff[a / 3])
    puff[b / 3] = Math.min(f, puff[b / 3])
  }
  smooth.set(puff)
  for (let k = 0; k < edges.length && lengths[k + 1] > 0; k += 2) {
    const a = edges[k] / 3,
      b = edges[k + 1] / 3
    smooth[a] = Math.min(smooth[a], 0.32 + 0.68 * puff[b])
    smooth[b] = Math.min(smooth[b], 0.32 + 0.68 * puff[a])
  }
  for (let k = 0, i = 0; k < s.n; k++, i += 9) {
    if (smooth[k] === 1) continue
    for (let v = i; v < i + 9; v++) rot[v] *= smooth[k]
  }
}

function orientations(s, x) {
  const { normal, rot, axes, temp } = s
  normals(x, s.tri, normal)
  frame(s, x, normal, temp)
  for (let a = 0; a < rot.length; a += 9)
    for (let k = 0; k < 3; k++)
      for (let q = 0; q < 3; q++) {
        rot[a + k * 3 + q] =
          temp[a + k] * axes[a + q] + temp[a + k + 3] * axes[a + q + 3] + temp[a + k + 6] * axes[a + q + 6]
      }
}
// The fine weave follows a continuous shell rather than the polygonal
// simulation edges. Smooth just the excess curvature compared with the
// sewn shape. A rigid transform and the untouched cloth both pass through.
function facing(s) {
  const { x, adj, display: p, rest, rot } = s
  orientations(s, x)
  for (let j = 0, a = 0; j < s.n; j++, a += 3) {
    const around = adj[j],
      r = a * 3,
      f = 1 / around.length
    let u = 0,
      v = 0,
      w = 0,
      xx = 0,
      yy = 0,
      zz = 0
    for (let k = 0; k < around.length; k++) {
      const i = around[k] * 3
      u += x[i]
      v += x[i + 1]
      w += x[i + 2]
      xx += rest[i]
      yy += rest[i + 1]
      zz += rest[i + 2]
    }
    xx = xx * f - rest[a]
    yy = yy * f - rest[a + 1]
    zz = zz * f - rest[a + 2]
    const ax = u * f - x[a] - rot[r] * xx - rot[r + 1] * yy - rot[r + 2] * zz
    const ay = v * f - x[a + 1] - rot[r + 3] * xx - rot[r + 4] * yy - rot[r + 5] * zz
    const az = w * f - x[a + 2] - rot[r + 6] * xx - rot[r + 7] * yy - rot[r + 8] * zz
    const d2 = ax * ax + ay * ay + az * az
    const weight = (0.53 * d2) / (d2 + 0.000043)
    p[a] = x[a] + ax * weight
    p[a + 1] = x[a + 1] + ay * weight
    p[a + 2] = x[a + 2] + az * weight
  }
  orientations(s, p)
  return p
}

// Relax small wrinkles only where a facet of the detailed fabric skin
// is substantially compressed. Work with a single shared vertex value
// across every edge so a crease cannot pull open a seam.
function finishWeave(s, g, out) {
  if (s.thick > 0.04 || s.stitches) return
  if (!g.hem) {
    const f = g.shape.index.array
    const links = new Uint32Array(f.length * 2)
    const count = array(g.v),
      lengths = array(f.length)
    for (let i = 0; i < f.length; i++) {
      const a = f[i],
        b = f[i % 3 === 2 ? i - 2 : i + 1]
      links[i * 2] = a
      links[i * 2 + 1] = b
      count[a]++
      count[b]++
      const d = norm(sub(g.base, 3 * a, g.base, 3 * b))
      lengths[i] = d > 0.0001 ? 1 / (d * d) : 0
    }
    g.hem = { count, links, lengths, weights: array(g.v), sum: array(out.length) }
  }
  const { links, count, lengths, weights, sum } = g.hem
  sum.fill(0)
  weights.fill(0)
  for (let i = 0; i < links.length; i += 2) {
    const a = links[i],
      b = links[i + 1],
      p = a * 3,
      q = b * 3
    const x = out[p] - out[q],
      y = out[p + 1] - out[q + 1],
      z = out[p + 2] - out[q + 2]
    sum[p] -= x
    sum[p + 1] -= y
    sum[p + 2] -= z
    sum[q] += x
    sum[q + 1] += y
    sum[q + 2] += z
    const ratio = (x * x + y * y + z * z) * lengths[i >> 1]
    if (ratio > 0.879) continue
    const response = Math.min(0.169, (0.879 - ratio) * 0.52)
    if (response > weights[a]) weights[a] = response
    if (response > weights[b]) weights[b] = response
  }
  for (let v = 0, i = 0; v < g.v; v++, i += 3) {
    if (weights[v] === 0) continue
    const factor = weights[v] / count[v]
    out[i] += factor * sum[i]
    out[i + 1] += factor * sum[i + 1]
    out[i + 2] += factor * sum[i + 2]
  }
}

// Multiple render vertices lie on each control edge of a padded quilt.
// Refit the fine gusset at compressed bends using its own triangle fan.
function settleFacing(s, g, out, binding) {
  if (!g.fan) {
    const tri = g.shape.index.array
    const ends = new Uint32Array(g.v + 1)
    for (let i = 0; i < tri.length; i++) ends[tri[i] + 1]++
    for (let i = 1; i < ends.length; i++) ends[i] += ends[i - 1]
    const off = ends.slice()
    const ids = new Uint32Array(tri.length)
    for (let i = 0; i < tri.length; i++) ids[off[tri[i]]++] = tri[i % 3 === 2 ? i - 2 : i + 1] * 3
    g.fan = { ends, ids, frame: array(out.length) }
  }
  const { ends, ids, frame } = g.fan
  const { ids: control, weights } = binding
  const { smooth } = s
  frame.set(out)
  for (let v = 0, k = 0; v < g.v; v++, k += 3) {
    const start = ends[v],
      end = ends[v + 1]
    const o = v * 4
    const bend =
      (1 - smooth[control[o]]) * weights[o] +
      (1 - smooth[control[o + 1]]) * weights[o + 1] +
      (1 - smooth[control[o + 2]]) * weights[o + 2]
    if (bend < 1 || start === end) continue
    const gain = Math.min(0.4, bend * 0.0175)
    let dx = 0,
      dy = 0,
      dz = 0
    for (let t = start; t < end; t++) {
      const j = ids[t]
      dx += frame[j]
      dy += frame[j + 1]
      dz += frame[j + 2]
    }
    const f = 1 / (end - start)
    out[k] += gain * (dx * f - frame[k])
    out[k + 1] += gain * (dy * f - frame[k + 1])
    out[k + 2] += gain * (dz * f - frame[k + 2])
  }
}

// The live skin is indexed, in local metres, and has float attributes.
// Compute the dynamic normals in place in a single pass over the triangles.
// A circumscribed sphere from the same AABB is conservative for picking.
function refreshSkin(shape) {
  const attrs = shape.attributes
  const pos = attrs.position.array
  normals(pos, shape.index.array, attrs.normal.array)
  attrs.normal.needsUpdate = attrs.position.needsUpdate = true
  let x0 = 1e9,
    y0 = 1e9,
    z0 = 1e9,
    x1 = -1e9,
    y1 = -1e9,
    z1 = -1e9
  for (let i = 0; i < pos.length; i += 3) {
    const a = pos[i],
      b = pos[i + 1],
      c = pos[i + 2]
    x0 = Math.min(x0, a)
    y0 = Math.min(y0, b)
    z0 = Math.min(z0, c)
    x1 = Math.max(x1, a)
    y1 = Math.max(y1, b)
    z1 = Math.max(z1, c)
  }
  if (shape.boundingBox) {
    shape.boundingBox.min.set(x0, y0, z0)
    shape.boundingBox.max.set(x1, y1, z1)
  }
  const sphere = shape.boundingSphere
  sphere.center.set((x0 + x1) * 0.5, (y0 + y1) * 0.5, (z0 + z1) * 0.5)
  sphere.radius = len(x1 - x0, y1 - y0, z1 - z0) * 0.500001
}

export function skin(s) {
  const { rot, origin } = s
  const x = facing(s)
  compress(s)
  for (let b = 0; b < s.pieces.length; b++) {
    const g = s.pieces[b]
    const { ids, weights, delta } = s.binding[b],
      out = g.shape.attributes.position.array
    for (let i = 0, v = 0; i < out.length; i += 3, v += 4) {
      let X = 0,
        Y = 0,
        Z = 0
      const dx = delta[i],
        dy = delta[i + 1],
        dz = delta[i + 2]
      for (let j = v; j < v + 4; j++) {
        const weight = weights[j]
        if (weight === 0) continue
        const p = ids[j] * 3,
          a = p * 3
        X += weight * (x[p] + rot[a] * dx + rot[a + 1] * dy + rot[a + 2] * dz)
        Y += weight * (x[p + 1] + rot[a + 3] * dx + rot[a + 4] * dy + rot[a + 5] * dz)
        Z += weight * (x[p + 2] + rot[a + 6] * dx + rot[a + 7] * dy + rot[a + 8] * dz)
      }
      out[i] = X / 255 - origin[0]
      out[i + 1] = Y / 255 - origin[1]
      out[i + 2] = Math.max(Z / 255, s.floor > 0.015 ? 0.0098 : 0.0011) - origin[2]
    }
    if (s.role === 'duvet') settleFacing(s, g, out, s.binding[b])
    else finishWeave(s, g, out)
    if (s.underlay && !s.underlay.awake && s.guide) s.guide(s, out)
    // Small ripples on the high resolution facing can extend beyond
    // their coarser control cage. Resolve against the mattress once more.
    if (s.role === 'bedspread') {
      const [cx, cy, cz, sx, sy, sz, r] = s.deck
      const top = cz + sz + 0.0015
      for (let i = 0; i < out.length; i += 3) {
        const x = out[i] + origin[0] - cx,
          y = out[i + 1] + origin[1] - cy,
          z = out[i + 2] + origin[2]
        if (z >= top || z < top - 0.055 || Math.abs(x) > sx || Math.abs(y) > sy) continue
        const a = Math.max(0, Math.abs(x) - sx + r),
          b = Math.max(0, Math.abs(y) - sy + r)
        const h = top - r + Math.sqrt(Math.max(0, r * r - a * a - b * b))
        if (h > z && a * a + b * b < r * r) out[i + 2] += h - z
      }
    }
    if (!s.stitches) refreshSkin(g.shape)
  }
  if (s.stitches)
    for (const [a, i, b, j] of s.stitches) {
      const left = a.shape.attributes.position.array,
        right = b.shape.attributes.position.array
      right[j] = left[i]
      right[j + 1] = left[i + 1]
      right[j + 2] = left[i + 2]
    }
  if (s.stitches) for (const g of s.pieces) refreshSkin(g.shape)
}

function garment(pattern, pack) {
  const { name, n } = pattern
  const body = pack.bodies.find((b) => b.name === name)
  const mat = pack.flex[name],
    role = mat.role
  const pieces = pack.geometry.filter((g) => g.flex === name)
  const rest = pattern.rest.map((v, i) => v + body.p[i % 3])
  const s = {
    ...pattern,
    pieces,
    body,
    role,
    origin: body.p.slice(),
    rest,
    mass: mat.mass_kg,
    x: rest.slice(),
    prev: rest.slice(),
    vel: array(n * 3),
    contact: array(n * 3),
    heads: new Int32Array(16384),
    next: new Int32Array(n),
    pairs: new Uint16Array(n * 24),
    limits: array(n * 12),
    low: array(3),
    high: array(3),
    surface: array(n * 7),
    squared: array(n),
    speed: 0,
    thick: Math.max(...pattern.rad),
    sep:
      role === 'duvet'
        ? 0.071
        : role === 'knit_throw'
          ? 0.033
          : role === 'wool_throw'
            ? 0.037
            : role === 'turned_sheet'
              ? 0.069
              : role === 'sheet'
                ? 0.064
                : role === 'coverlet'
                  ? 0.072
                  : name === 'Throw'
                    ? 0.063
                    : 0.058,
    floor: pack.id === 'C1' ? 0.02 : pack.id === 'M1' ? 0.018 : 0.014,
    setting: name === 'Throw' ? [0.271, 0.000009, 3.8, 0.068, 1.62] : parameters[role],
    awake: false,
    changed: false,
    ticks: 0,
    quiet: 0,
  }
  material(s)
  if (name === 'Turn_down') {
    const points = new Map()
    const keyOf = (b, i) =>
      b.ids[i] +
      '-' +
      b.ids[i + 1] +
      '-' +
      b.ids[i + 2] +
      '-' +
      b.ids[i + 3] +
      '-' +
      b.weights[i] +
      '-' +
      b.weights[i + 1] +
      '-' +
      b.weights[i + 2]
    for (let k = 0; k < 2; k++)
      for (let j = 0; j < s.pieces[k].v; j++) {
        const code = keyOf(s.binding[k], 4 * j)
        if (!points.has(code)) points.set(code, [])
        points.get(code).push([s.pieces[k], 3 * j])
      }
    s.stitches = []
    const band = s.pieces[2]
    for (let i = 0; i < band.v; i++) {
      const hits = points.get(keyOf(s.binding[2], i * 4)) ?? []
      for (const [g, a] of hits) {
        if (norm(sub(g.base, a, band.base, i * 3)) < 0.00001) {
          s.stitches.push([g, a, band, i * 3])
          break
        }
      }
    }
  }
  makeSkin(s)
  updateBounds(s)
  body.fabric = name
  return s
}

export const rooms = {
  E1: {
    frame: 'Divan_mattress',
    deck: [0.012, -1.252, 0.337, 0.752, 1.045, 0.119, 0.04],
    stand: ['Divan', 0.012, -1.252, 0.122, 0.777, 1.067, 0.097, 0.008],
  },
  E2: { frame: 'Sofa', deck: [-0.787, -0.427, 0.291, 0.928, 0.394, 0.165, 0.045] },
  M1: {
    frame: 'Oak_bed_mattress',
    deck: [-0.01, -1.168, 0.31, 0.8, 1.004, 0.096, 0.036],
    stand: ['Oak_bed', -0.01, -1.168, 0.122, 0.855, 1.057, 0.103, 0.008],
  },
  C1: {
    frame: 'Pocket_mattress',
    deck: [-0.013, -1.305, 0.323, 0.853, 0.984, 0.115, 0.049],
    stand: ['Upholstered_frame', -0.013, -1.306, 0.161, 0.882, 1.014, 0.094, 0.012],
  },
}
function boxesFor(pack) {
  const room = rooms[pack.id]
  const list = []
  function box(name, def) {
    const b = pack.bodies.find((x) => x.name === name)
    if (b) list.push({ body: b, def, box: def.slice() })
  }
  box(room.frame, room.deck)
  if (room.stand) box(room.stand[0], room.stand.slice(1))
  if (pack.id === 'E1') box('Divan', [0.012, -1.252, 0.22, 0.772, 0.16, 0.04, 0.007])
  if (pack.id === 'E2') {
    // Exposed feet are separate from the upholstered seat.
    for (const x of [-1.594, 0.02])
      for (const y of [-0.752, -0.102]) box('Sofa', [x, y, 0.091, 0.0238, 0.018, 0.091, 0.006])
    box('Sofa', [0.103, -0.5, 0.576, 0.0535, 0.293, 0.116, 0.047])
    box('Sofa', [-1.677, -0.5, 0.576, 0.0535, 0.293, 0.116, 0.047])
    box('Sofa', [-0.787, -0.115, 0.592, 0.914, 0.084, 0.257, 0.056])
    box('Tea_table', [-0.698, -1.678, 0.32, 0.576, 0.29, 0.097, 0.018])
  }
  if (pack.id === 'C1') box('Ottoman', [0.018, -2.687, 0.199, 0.592, 0.226, 0.193, 0.029])
  for (const b of pack.bodies) {
    if (
      pack.flex[b.name]?.role !== 'pillow' &&
      !/nightstand$|_stand$|^Timber_table$|^Dressing_seat$/.test(b.name)
    )
      continue
    const gs = pack.geometry.filter((g) => g.b === pack.bodies.indexOf(b))
    if (!gs.length) continue
    const lo = [Infinity, Infinity, Infinity],
      hi = lo.map((v) => -v)
    for (const g of gs)
      for (let i = 0; i < 3; i++) {
        lo[i] = Math.min(lo[i], g.l[i] + b.p[i])
        hi[i] = Math.max(hi[i], g.l[i] + b.p[i] + g.a[i] * 65535)
      }
    const c = hi.map((v, k) => (lo[k] + v) * 0.5)
    const pillow = pack.flex[b.name]?.role === 'pillow'
    const ext = hi.map((v, k) => (v - lo[k]) * (pillow ? (k === 1 ? 0.43 : k === 2 ? 0.49 : 0.48) : 0.5))
    if (pack.id === 'E1' && pillow) {
      ext[0] += 0.014
      ext[1] += 0.03
      ext[2] += 0.005
    }
    if (pack.id === 'E2' && pillow) {
      ext[2] -= 0.009
      c[2] += 0.009
    }
    const byBed = pack.id === 'C1' && /_stand$/.test(b.name)
    if (byBed) {
      // Let the thick border wrap around the cabinet without kinking
      // one row of the control net against a sharp right angle.
      ext[0] += 0.016
      ext[1] += 0.018
    }
    box(b.name, [...c, ...ext, Math.min(pillow ? 0.052 : byBed ? 0.046 : 0.008, ...ext)])
    if (pillow) list.at(-1).box.pillow = true
  }
  return list
}

function pinch(s, point) {
  const { x, adj } = s
  let best = 1e9,
    near = 0
  for (let j = 0; j < s.n; j++) {
    const a = 3 * j
    const d = (x[a] - point[0]) ** 2 + (x[a + 1] - point[1]) ** 2 + (x[a + 2] - point[2]) ** 2
    if (d < best) {
      near = j
      best = d
    }
  }
  // A short geodesic determines which neighbours move with the grasp.
  // Euclidean distance alone would seize both sides of an existing fold.
  const radius = s.setting[3]
  const path = array(s.n)
  path.fill(1e8)
  path[near] = 0
  const queue = [near]
  for (let p = 0; p < queue.length; p++) {
    const j = queue[p]
    for (const k of adj[j]) {
      const dist = path[j] + norm(sub(s.rest, 3 * k, s.rest, 3 * j))
      if (dist + 1e-6 < path[k]) {
        queue.push(k)
        path[k] = dist
      }
    }
  }
  const nodes = []
  for (let j = 0; j < s.n; j++)
    if (path[j] < radius * 1.6) {
      const a = j * 3
      nodes.push([a, x[a], x[a + 1], x[a + 2], 0.94 * Math.exp(-2.5 * (path[j] / radius) ** 2)])
    }
  const span = array(s.n)
  for (let j = 0; j < s.n; j++) {
    const a = j * 3,
      b = near * 3
    span[j] = Math.max(norm(sub(s.x, a, s.x, b)) + 0.002, path[j] * 1.016 + 0.003)
  }
  return {
    s,
    index: near * 3,
    nodes,
    span,
    at: point.slice(),
    start: Array.from(x.subarray(near * 3, near * 3 + 3)),
    step: array(3),
    motion: array(3),
    goal: array(3),
  }
}
function drive(g) {
  const { step: p, goal: q, motion: v } = g
  // A critically damped hand with a bounded approach speed prevents a
  // large mouse/touch delta from tearing one row away in a single step.
  let mag = 0
  for (let k = 0; k < 3; k++) {
    v[k] += H * (q[k] - p[k]) * 1120 - v[k] * Math.min(0.81, H * 53)
    mag += v[k] * v[k]
  }
  const u = Math.min(1, 2.15 / Math.sqrt(mag + 1e-9))
  for (let k = 0; k < 3; k++) {
    v[k] *= u
    p[k] += H * v[k]
  }
}
function grasp(g) {
  const x = g.s.x,
    p = g.step
  for (const node of g.nodes) {
    const i = node[0],
      f = node[4]
    x[i] += (node[1] + p[0] - x[i]) * f
    x[i + 1] += (node[2] + p[1] - x[i + 1]) * f
    x[i + 2] += (node[3] + p[2] - x[i + 2]) * f
  }
}

function limitStrain(g) {
  const { s, span, start, step } = g
  const x = s.x,
    dx = start[0] + step[0],
    dy = start[1] + step[1],
    dz = start[2] + step[2]
  for (let i = 0, k = 0; i < x.length; i += 3, k++) {
    const a = x[i] - dx,
      b = x[i + 1] - dy,
      c = x[i + 2] - dz
    const d = a * a + b * b + c * c,
      m = span[k]
    if (d <= m * m) continue
    const l = Math.sqrt(d),
      f = Math.min(0.004, (l - m) * 0.56) / l
    x[i] -= a * f
    x[i + 1] -= b * f
    x[i + 2] -= c * f
  }
}

// A pillow rests on the local top of the covers. MuJoCo sees a simplified
// proxy, so resolve the last few millimetres on the rendered surface too.
// All offsets are relative to the current rigid pose, never accumulated.
function bedding(pack, panel, deck) {
  const pillows = deck.filter((c) => c.box.pillow)
  const base = deck[0].def
  const top = base[2] + base[5]
  const covers = panel.filter(
    (s) => s.role === 'duvet' || s.name === 'Folded_sheet' || s.name === 'Knit_throw'
  )
  const h = 0.023,
    scale = 1 / h
  const minX = base[0] - base[3] - 0.13,
    minY = base[1] - base[4] - 0.13
  const nx = Math.ceil((2 * base[3] + 0.26) * scale),
    ny = Math.ceil((2 * base[4] + 0.26) * scale)
  const grid = array(nx * ny)
  let fresh = false
  for (const c of pillows) {
    const id = pack.bodies.indexOf(c.body)
    c.skin = pack.geometry.filter((g) => g.b === id && g.flex && g.base)
    c.z = c.body.p[2]
  }
  function sample() {
    grid.fill(-1)
    for (const s of covers) {
      const [ox, oy, oz] = s.origin
      for (const g of s.pieces) {
        const x = g.shape.attributes.position.array
        for (let k = 0; k < x.length; k += 3) {
          const z = x[k + 2] + oz
          if (z < top - 0.002 || z > top + 0.195) continue
          const u = Math.floor((x[k] + ox - minX) * scale),
            v = Math.floor((x[k + 1] + oy - minY) * scale)
          if (u < 0 || v < 0 || u >= nx || v >= ny) continue
          const pos = u + v * nx
          if (grid[pos] < z) grid[pos] = z
        }
      }
    }
    fresh = true
  }
  function resolve(rigid, updated) {
    if (updated || !fresh) sample()
    for (const c of pillows) {
      const b = c.body,
        p = b.node.position
      if (rigid) c.z = p.z
      const px = p.x,
        py = p.y,
        pz = c.z
      if (
        Math.abs(px - base[0]) > base[3] + 0.39 ||
        Math.abs(py - base[1]) > base[4] + 0.25 ||
        pz > top + 0.59 ||
        pz < top - 0.015
      ) {
        p.z = pz
        continue
      }
      const { x, y, z, w } = b.node.quaternion
      const x0 = 1 - 2 * (y * y + z * z),
        x1 = 2 * (x * y - z * w),
        x2 = 2 * (x * z + y * w)
      const y0 = 2 * (x * y + z * w),
        y1 = 1 - 2 * (x * x + z * z),
        y2 = 2 * (y * z - x * w)
      const z0 = 2 * (x * z - y * w),
        z1 = 2 * (y * z + x * w),
        z2 = 1 - 2 * (x * x + y * y)
      let rise = 0
      for (const g of c.skin) {
        const v = g.shape.attributes.position.array
        for (let i = 0; i < v.length; i += 3) {
          const a = v[i],
            b = v[i + 1],
            d = v[i + 2]
          const low = pz + a * z0 + b * z1 + d * z2
          if (low > top + 0.198 || low < top - 0.033) continue
          const ix = Math.floor((px + a * x0 + b * x1 + d * x2 - minX) * scale)
          const iy = Math.floor((py + a * y0 + b * y1 + d * y2 - minY) * scale)
          if (ix < 1 || ix >= nx - 1 || iy < 1 || iy >= ny - 1) continue
          const m = iy * nx + ix
          const surf = Math.max(
            grid[m - nx - 1],
            grid[m - nx],
            grid[m - nx + 1],
            grid[m - 1],
            grid[m],
            grid[m + 1],
            grid[m + nx - 1],
            grid[m + nx],
            grid[m + nx + 1]
          )
          if (surf > low - 0.003 && surf < low + 0.05) rise = Math.max(rise, surf + 0.0027 - low)
        }
      }
      p.z = pz + Math.min(0.043, rise)
    }
  }
  function reset() {
    fresh = false
    for (const c of pillows) c.body.node.position.z = c.z
  }
  // The high resolution hem can bow below the control grid when folded.
  // Limit only small penetrations on upward-facing, stationary covers.
  function guide(s, out) {
    if (!fresh) sample()
    const [ox, oy, oz] = s.origin
    for (let i = 0; i < out.length; i += 3) {
      const z = out[i + 2] + oz
      if (z < top || z > top + 0.2) continue
      const x = out[i] + ox,
        y = out[i + 1] + oy
      if (Math.abs(x - base[0]) > base[3] - 0.052 || Math.abs(y - base[1]) > base[4] - 0.052) continue
      const ix = Math.floor((x - minX) * scale),
        iy = Math.floor((y - minY) * scale),
        m = iy * nx + ix
      const surface = Math.max(grid[m], grid[m - 1], grid[m + 1], grid[m - nx], grid[m + nx])
      const correction = surface + 0.0011 - z
      if (correction > 0 && correction < 0.022) out[i + 2] += correction
    }
  }
  return { resolve, reset, guide }
}

export function fabricSystem(pack, pattern) {
  if (!pattern) return null
  const panel = pattern.map((p) => garment(p, pack))
  const duvet = panel.find((s) => s.role === 'duvet')
  const byName = new Map(panel.map((s) => [s.name, s]))
  const deck = boxesFor(pack),
    boxes = deck.map((o) => o.box)
  const supports = bedding(pack, panel, deck)
  const order = panel.slice().sort((a, b) => Number(b === duvet) - Number(a === duvet))
  for (const s of panel) {
    s.deck = boxes[0]
    if (s.role === 'sheet' || s.role === 'coverlet' || s.role === 'turned_sheet') {
      s.underlay = duvet
      s.guide = supports.guide
    }
    s.against = panel
      .filter((d) => d !== s && s !== duvet)
      .map((d) => ({ d, surface: array(s.n * 7), squared: array(s.n), used: false }))
  }
  let g = null,
    remaining = 0,
    nap = 0,
    timer = 0,
    last = ''

  function wake(s) {
    s.awake = true
    s.quiet = 0
    s.changed = true
    if (s === duvet) for (const other of panel) if (other !== s) wake(other)
  }
  function sync() {
    // Render deformable positions in world space even while the rigid
    // engine updates its independent body transforms.
    for (const s of panel) {
      s.body.node.position.fromArray(s.origin)
      s.body.node.quaternion.identity()
    }
    supports.resolve(true, false)
    trackSupports()
  }
  function trackSupports() {
    for (const c of deck) {
      const p = c.body.node.position
      c.box[0] = c.def[0] + p.x - c.body.p[0]
      c.box[1] = c.def[1] + p.y - c.body.p[1]
      c.box[2] = c.def[2] + p.z - c.body.p[2]
    }
  }
  function grab(name, point) {
    const s = byName.get(name)
    if (!s) return false
    g = pinch(s, point)
    wake(s)
    last = name
    nap = 0
    timer = 0
    return true
  }
  function move(dx, dy, dz) {
    if (!g) return
    const { at, goal } = g
    goal[0] = clamp(at[0] + dx, -2.56, 2.56) - at[0]
    goal[1] = clamp(at[1] + dy, -4.58, -0.12) - at[1]
    goal[2] = clamp(at[2] + dz, 0.036, 2.3) - at[2]
  }
  function release() {
    g = null
    nap = 0
    timer = 0
  }
  function reset() {
    supports.reset()
    g = null
    remaining = nap = timer = 0
    last = ''
    for (const s of panel) {
      s.x.set(s.rest)
      s.prev.set(s.rest)
      s.vel.fill(0)
      s.normal.set(s.baseNormals)
      if (s.bvh) s.bvh.refit = -1
      s.awake = false
      s.changed = false
      s.speed = s.quiet = s.ticks = 0
      updateBounds(s)
      for (const batch of s.pieces) {
        const geom = batch.shape,
          attr = geom.attributes
        attr.position.array.set(batch.base)
        attr.normal.array.set(batch.normals)
        attr.position.needsUpdate = attr.normal.needsUpdate = true
        geom.computeBoundingSphere()
        if (geom.boundingBox) geom.computeBoundingBox()
      }
    }
  }
  function substep() {
    if (g) drive(g)
    for (const s of order)
      if (s.awake) {
        s.ticks++
        // Once a folded coverlet has landed, energy dissipates in its filling
        // and the initial sliding contact transitions to static friction.
        const settle = !g && s.role === 'coverlet' ? clamp((timer - 0.54) * 2.0, 0, 1) : 0
        advance(s, settle)
        updateBounds(s)
        if (s.ticks % 2 === 1) pairs(s)
        for (const pair of s.against) {
          const d = pair.d
          const pad = 0.145
          pair.used = true
          for (let dim = 0; dim < 3; dim++)
            if (s.low[dim] > d.high[dim] + pad || s.high[dim] < d.low[dim] - pad) pair.used = false
          if (pair.used) layers(s, d, pair)
        }
        for (let p = 0; p < passes; p++) {
          if (s === g?.s) {
            if (p === 0 || p === 2) limitStrain(g)
            grasp(g)
          }
          if ((p & 1) === 0) bend(s)
          fibers(s, p)
          if (p === 2 || p === 5 || p === passes - 1) separate(s)
          if (p === 0 || p === 3 || p === passes - 1) {
            const final = p === passes - 1
            for (const pair of s.against) if (pair.used) cushion(s, pair, final)
            hardContacts(s, boxes, final)
          }
        }
        finish(s, !g || s !== g.s, settle)
      }
  }
  function step(delta, render = true) {
    if (!g && !order.some((s) => s.awake)) return false
    remaining = Math.min(0.073, remaining + Math.max(0, delta))
    let count = 0
    while (remaining >= H - 1e-8) {
      substep()
      remaining -= H
      count++
    }
    if (!count) return false
    let speed = 0
    for (const s of panel)
      if (s.awake) {
        if (render) skin(s)
        speed = Math.max(speed, s.speed)
      }
    if (render) {
      supports.resolve(
        false,
        order.some(
          (s) => s.awake && (s.role === 'duvet' || s.name === 'Folded_sheet' || s.name === 'Knit_throw')
        )
      )
      trackSupports()
    }
    if (!g) {
      timer += count * H
      nap = speed < 0.014 ? nap + H * count : 0
      // Sleep in the new draped configuration. A second grasp starts
      // there. Only the explicit Reset command restores the input pose.
      if (nap > 0.26 || timer > 5) {
        for (const s of order) {
          s.awake = false
          s.vel.fill(0)
        }
        remaining = 0
      }
    }
    return true
  }
  return {
    panel,
    byName,
    boxes,
    grab,
    move,
    sync,
    step,
    release,
    reset,
    get heavy() {
      return Boolean(duvet?.awake)
    },
    get hand() {
      return g
    },
    get last() {
      return last
    },
    get active() {
      return !!g || order.some((s) => s.awake)
    },
  }
}
