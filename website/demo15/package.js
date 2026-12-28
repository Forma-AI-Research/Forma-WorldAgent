// All surface images use Blender's UV coordinates. Positions are in metres.
// The browser loads a single room at a time, after Explore has been requested.
import * as T from 'three'
const decoder = new TextDecoder()
const tick = () => new Promise((resolve) => setTimeout(resolve, 0))

export async function unpackRoom(url, signal, progress) {
  // Stream a single large, versioned room without writing it to the
  // browser HTTP cache. Chromium may reject a concurrent cache writer.
  const response = await fetch(url, { signal, cache: 'no-store' })
  if (!response.ok) throw new Error('Scene files unavailable (' + response.status + ')')
  const total = Number(response.headers.get('Content-Length'))
  let received = 0
  const meter = new TransformStream({
    transform(chunk, controller) {
      received += chunk.length
      if (total) progress(Math.min(0.49, (received / total) * 0.49))
      controller.enqueue(chunk)
    },
  })
  const buffer = await new Response(
    response.body.pipeThrough(meter).pipeThrough(new DecompressionStream('gzip')),
  ).arrayBuffer()
  signal.throwIfAborted()
  const { pack, images } = decodeGeometry(buffer)
  progress(0.66)
  return await loadTextures(pack, images, signal, progress)
}

export function decodeGeometry(buffer) {
  const view = new DataView(buffer)
  let p = 4
  const bytes = (n) => {
    const a = new Uint8Array(buffer, p, n)
    p += n
    return a
  }
  const pack = JSON.parse(decoder.decode(bytes(view.getUint32(0, true))))
  if (![2,3,4,5,6].includes(pack.format)) throw new Error('Unsupported scene format')
  for (const batch of pack.geometry) {
    const n = batch.v,
      positions = new Float32Array(n * 3),
      normals = new Float32Array(n * 3)
    const uv = new Float32Array(n * 2),
      colors = new Uint8Array(n * 3)
    for (let i = 0; i < n; ++i, p += 14) {
      for (let c = 0; c < 3; c++) {
        positions[3 * i + c] = batch.l[c] + view.getUint16(p + 2 * c, true) * batch.a[c]
        normals[3 * i + c] = view.getUint8(p + 6 + c) / 127.5 - 1
      }
      colors[3 * i] = colors[3 * i + 1] = colors[3 * i + 2] = view.getUint8(p + 9)
      uv[i * 2] = batch.l[3] + view.getUint16(p + 10, true) * batch.a[3]
      uv[i * 2 + 1] = batch.l[4] + view.getUint16(p + 12, true) * batch.a[4]
    }
    const u16 = n < 65536
    const ii = bytes(batch.f * 3 * (u16 ? 2 : 4)).slice()
    batch.shape = new T.BufferGeometry()
    batch.shape.setAttribute('position', new T.BufferAttribute(positions, 3))
    batch.shape.setAttribute('normal', new T.BufferAttribute(normals, 3))
    batch.shape.setAttribute('color', new T.BufferAttribute(colors, 3, true))
    batch.shape.setAttribute('uv', new T.BufferAttribute(uv, 2))
    batch.shape.setIndex(
      new T.BufferAttribute(u16 ? new Uint16Array(ii.buffer) : new Uint32Array(ii.buffer), 1),
    )
    if (batch.k) {
      const clip = pack.actions.find((v) => v.name === 'Press')
      batch.displacements = new Int16Array(bytes(batch.k * n * 6).slice().buffer)
      batch.weights = new Float32Array(bytes(batch.k * clip.frames * 4).slice().buffer)
    }
    if (batch.guide) {
      const {count,frames} = batch.guide
      const width = count*3
      batch.guide.indices = new Uint16Array(bytes(n*2).slice().buffer)
      const samples = new Int16Array(bytes(width*frames*2).slice().buffer)
      for (let i=width;i<samples.length;i++) samples[i]+=samples[i-width]
      batch.guide.samples = samples
    }
    if (batch.takes) {
      batch.variants = {}
      for (const [name,k] of batch.takes) {
        const clip = pack.actions.find(v=>v.name===name)
        if (!clip || !clip.lift) throw new Error('Unknown textile sequence')
        const key = batch.sharedBasis?.[name]
        const source = key === 'Press' ? batch : batch.variants[key]
        if (key && (pack.format !== 6 || !source || source.k !== k || source.displacements.length !== k*n*3))
          throw new Error('Invalid textile basis reference')
        // The basis is read-only. Each trial uses its own coefficients.
        batch.variants[name] = {
          k, displacements:key ? source.displacements : new Int16Array(bytes(k*n*6).slice().buffer),
          weights:new Float32Array(bytes(k*clip.frames*4).slice().buffer),
        }
      }
    }
    batch.shape.computeBoundingSphere()
  }
  for (const a of pack.actions) a.track = new Float32Array(bytes(a.frames * a.b.length * 28).slice().buffer)
  const images = pack.textures.map((n) => new Blob([bytes(n)], { type: 'image/webp' }))
  if (p !== buffer.byteLength) throw new Error('Incomplete mesh stream')
  return { pack, images }
}

async function loadTextures(pack, images, signal, progress) {
  const maps = []
  pack.maps = maps
  pack.dispose = () => {
    pack.geometry.forEach((b) => b.shape.dispose())
    maps.forEach((t) => {
      t.image?.close?.()
      t.dispose()
    })
  }
  try {
    for (let i = 0; i < images.length; i += 8) {
      signal.throwIfAborted()
      const bitmaps = await Promise.all(
        images
          .slice(i, i + 8)
          .map((blob) =>
            createImageBitmap(blob, { imageOrientation: 'flipY', colorSpaceConversion: 'none' }),
          ),
      )
      for (const bitmap of bitmaps) {
        const texture = new T.Texture(bitmap)
        texture.flipY = false
        texture.colorSpace = T.SRGBColorSpace
        texture.wrapS = texture.wrapT = T.RepeatWrapping
        texture.anisotropy = 4
        texture.needsUpdate = true
        maps.push(texture)
      }
      progress(0.66 + (0.25 * maps.length) / images.length)
      if (i % 32 === 0) await tick()
    }
    for (const d of Object.values(pack.materials))
      if (d.bump != null) maps[d.bump].colorSpace = T.NoColorSpace
    signal.throwIfAborted()
    return pack
  } catch (e) {
    pack.dispose()
    throw e
  }
}
