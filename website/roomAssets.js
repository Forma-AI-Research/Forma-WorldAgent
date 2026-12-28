import * as T from 'three'

// Shared USD mesh decoder for the MuJoCo gallery and the dependency inspector.
export async function loadAssets(base, signal) {
  const load = async (file) => {
    let res = await fetch(base + file, { signal })
    if (!res.ok) throw Error('Missing ' + file)
    return res
  }
  return Promise.all([
    load('scene.json').then((r) => r.json()),
    load('geometry.bin.gz').then(async (r) => {
      const data = await r.arrayBuffer()
      if (new Uint8Array(data)[0] !== 31) return data
      return new Response(
        new Blob([data]).stream().pipeThrough(new DecompressionStream('gzip')),
      ).arrayBuffer()
    }),
  ])
}

export function materialLibrary(base, invalidate) {
  const tex = {},
    loader = new T.TextureLoader()
  function map(name) {
    if (!name) return null
    if (!tex[name]) {
      const t = loader.load(base + name, invalidate)
      if (name === 'layer.png') t.channel = 1
      else {
        t.colorSpace = T.SRGBColorSpace
        t.wrapS = t.wrapT = T.RepeatWrapping
      }
      t.anisotropy = 4
      tex[name] = t
    }
    return tex[name]
  }

  function meshFrom(m, buffer) {
    const g = new T.BufferGeometry(),
      v = new Uint16Array(buffer, m.pos, m.v * 3),
      pos = new Float32Array(v.length)
    for (let i = 0; i < v.length; i++) pos[i] = m.a[i % 3] + (v[i] / 65535) * m.b[i % 3]
    g.setAttribute('position', new T.BufferAttribute(pos, 3))
    g.setAttribute('normal', new T.BufferAttribute(new Int8Array(buffer, m.normal, m.v * 3), 3, true))
    g.setAttribute('uv', new T.BufferAttribute(new Float32Array(buffer, m.uv, m.v * 2), 2))
    if (m.layer !== undefined)
      g.setAttribute('uv1', new T.BufferAttribute(new Float32Array(buffer, m.layer, m.v * 2), 2))
    g.setIndex(new T.BufferAttribute(new (m.v > 65535 ? Uint32Array : Uint16Array)(buffer, m.idx, m.i), 1))
    let frost = m.n === 'workRun_frost',
      alpha = frost ? 1 : m.alpha
    const material = new T.MeshStandardMaterial({
      color: m.tex ? 0xffffff : new T.Color(...m.color),
      map: map(m.tex),
      alphaMap: frost ? map('layer.png') : null,
      roughness: m.rough ?? 0.72,
      metalness: m.metal * 0.45,
      side: T.DoubleSide,
      transparent: alpha < 1 || frost,
      opacity: alpha,
    })
    material.userData = { alpha, frost }
    const mesh = new T.Mesh(g, material)
    return mesh
  }
  return {
    meshFrom,
    dispose() {
      Object.values(tex).forEach((t) => t.dispose())
    },
  }
}
