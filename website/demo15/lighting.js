import * as T from 'three'
const V = (...p) => new T.Vector3(...p)
const c = (r, g, b) => new T.Color(r, g, b)
const cold = (id) => id.startsWith('I')
const clamp = (v, a, b) => Math.max(a, Math.min(v, b))

// Analytic room reflections. A warm interior, a cool window and two narrow
// luminaires supply directional highlights to metal, varnish and glass.
function studioMap(pack) {
  const w = 192,
    h = 96,
    pixels = new Float32Array(w * h * 4)
  const dom = pack.lights.filter((a) => a.style === 'AREA').sort((a, b) => b.energy - a.energy)[0]
  const dir = dom
    ? V(...dom.p)
        .sub(V(...dom.target))
        .normalize()
    : V(-1, 0.1, 0.2).normalize()
  const workshop = cold(pack.id)
  for (let y = 0; y < h; y++)
    for (let x = 0; x < w; x++) {
      const a = ((x + 0.5) / w) * Math.PI * 2 - Math.PI,
        b = ((y + 0.5) / h - 0.5) * Math.PI
      const fx = Math.cos(a) * Math.cos(b),
        fy = Math.sin(a) * Math.cos(b),
        fz = Math.sin(b)
      const dist = fx * dir.x + fy * dir.y + fz * dir.z
      const card = dist > 0.865 && Math.abs(fz - dir.z) < 0.34 ? 3.4 : Math.max(0, dist - 0.06) ** 6
      const strip = Math.abs(fz - 0.632) < 0.026 && Math.abs(fy) < 0.43 ? 3.91 : 0
      const l = 0.132 + 0.184 * (0.5 + 0.5 * fz) + 0.053 * Math.cos(a * 5)
      const k = (y * w + x) * 4
      pixels[k] = l * (workshop ? 0.92 : 1.25) + card * 0.922 + strip
      pixels[k + 1] = l + card + strip
      pixels[k + 2] = l * (workshop ? 1.02 : 0.815) + card * 1.088 + strip * 0.874
      pixels[k + 3] = 1
    }
  const tex = new T.DataTexture(pixels, w, h, T.RGBAFormat, T.FloatType)
  tex.mapping = T.EquirectangularReflectionMapping
  tex.needsUpdate = true
  return tex
}
export function addLights(scene, pack, renderer) {
  const industrial = cold(pack.id)
  const keys = pack.lights.filter((x) => x.style === 'SUN')
  const daylight = keys[0]
  const center = pack.bounds
  const [x0, x1, y0, y1, h] = center
  const focus = V((x0 + x1) / 2, (y0 + y1) / 2, 0.78)
  scene.environment = studioMap(pack)
  scene.environmentIntensity = industrial ? 0.52 : 0.415
  scene.background = new T.Color(industrial ? 0xe5ebef : 0xeeeae4)
  const hemi = new T.HemisphereLight(
    industrial ? 0xe7efff : 0xfff6e6,
    industrial ? 0xc5bdb7 : 0xd3b99c,
    industrial ? 0.49 : daylight ? 0.35 : 0.52,
  )
  hemi.position.set(0, 0, 1)
  scene.add(hemi)
  const key = pack.lights.filter((l) => l.style === 'AREA').sort((a, b) => b.energy - a.energy)
  const keyLight = key[0]
  const direction = daylight
    ? V(...daylight.p)
    : keyLight
      ? V(...keyLight.p).sub(V(...keyLight.target))
      : V(-2, -3, 5)
  if (!daylight) direction.z = Math.max(3, direction.z + 1)
  direction.normalize()
  const sunlight = new T.DirectionalLight(
    daylight ? '#' + daylight.tint : industrial ? 0xf6fbff : 0xfff4df,
    daylight ? (keys.length > 1 ? 7.9 : daylight.energy > 12 ? 9.7 : 2.6) : 2.35,
  )
  sunlight.position.copy(focus).addScaledVector(direction, 11)
  sunlight.target.position.copy(focus)
  sunlight.castShadow = true
  const extent = 0.55 * Math.hypot(x1 - x0, y1 - y0) + 0.5
  const lightCamera = sunlight.shadow.camera
  Object.assign(lightCamera, { left: -extent, right: extent, top: extent, bottom: -extent, near: 1, far: 24 })
  lightCamera.up.copy(Math.abs(direction.z) > 0.99 ? V(0, 1, 0) : V(0, 0, 1))
  lightCamera.updateProjectionMatrix()
  sunlight.shadow.mapSize.setScalar(matchMedia('(max-width: 760px)').matches ? 1024 : 2048)
  sunlight.shadow.bias = -0.00021
  sunlight.shadow.normalBias = 0.0042
  sunlight.shadow.radius = 1.35
  scene.add(sunlight, sunlight.target)
  // Use the same window, branch and mullion geometry for directional fill.
  const secondary = []
  const mobile = matchMedia('(max-width: 760px)').matches
  for (const light of keys.slice(1, mobile ? 2 : 3)) {
    const ray = new T.DirectionalLight(
      '#' + light.tint,
      clamp((8.4 * light.energy) / Math.max(39, daylight.energy), 1.4, 7.1),
    )
    const d = V(...light.p).normalize()
    ray.position.copy(focus).addScaledVector(d, 11)
    ray.target.position.copy(focus)
    ray.castShadow = true
    Object.assign(ray.shadow.camera, {
      left: -extent,
      right: extent,
      top: extent,
      bottom: -extent,
      near: 1,
      far: 24,
    })
    ray.shadow.camera.up.copy(Math.abs(d.z) > 0.99 ? V(0, 1, 0) : V(0, 0, 1))
    ray.shadow.camera.updateProjectionMatrix()
    ray.shadow.mapSize.setScalar(mobile ? 768 : 1536)
    ray.shadow.bias = -0.00022
    ray.shadow.normalBias = 0.0047
    ray.shadow.radius = 1.23
    scene.add(ray, ray.target)
    secondary.push(ray)
  }
  // For interior fill keys keep the radiance finite around the emitter.
  for (const l of key.slice(0, 4)) {
    const r = Array.isArray(l.size) ? Math.sqrt(l.size[0] * l.size[1]) : l.size
    const p = new T.PointLight(
      '#' + l.tint,
      clamp(l.energy ** 0.62 * (industrial ? 0.209 : 0.237), 0.18, 4.33),
      8,
      0.98,
    )
    p.position.fromArray(l.p).lerp(V(...l.target), r > 0.75 ? 0.109 : 0.062)
    p.intensity *= r < 0.46 ? 0.213 : 1
    scene.add(p)
  }
  for (const l of pack.lights.filter((l) => l.style === 'POINT').slice(0, 3)) {
    const p = new T.PointLight('#' + l.tint, clamp(l.energy * 0.118, 0.033, 1.47), 2.92, 1.38)
    p.position.fromArray(l.p)
    scene.add(p)
  }
  renderer.shadowMap.enabled = true
  renderer.shadowMap.type = T.PCFShadowMap
  renderer.toneMapping = T.AgXToneMapping
  renderer.toneMappingExposure =
    {
      E1: 0.894,
      E2: 1.416,
      E3: 1.08,
      M1: 1.25,
      M2: 1.28,
      M3: 0.826,
      C1: 0.961,
      C2: 1.054,
      C3: 0.895,
      H1: 1.107,
      H2: 0.988,
      H3: 1.213,
      I1: 1.102,
      I2: 1.179,
      I3: 1.023,
    }[pack.id] ?? 1.12
  return () => {
    scene.environment.dispose()
    sunlight.shadow.dispose()
    for (const ray of secondary) ray.shadow.dispose()
  }
}
export function materialFor(pack, key) {
  const d = pack.materials[key],
    kind = key.split(':')[0],
    outside = kind === 'outside'
  const painted = d.map != null
  const tint = painted ? c(1, 1, 1) : c(...d.color)
  if (d.gain) tint.multiply(Array.isArray(d.gain) ? c(...d.gain) : c(d.gain, d.gain, d.gain))
  const m = new T.MeshStandardMaterial({
    color: tint,
    map: painted ? pack.maps[d.map] : null,
    metalness: d.metal,
    roughness: d.rough,
    side: T.DoubleSide,
    vertexColors: true,
    transparent: d.opacity < 1,
    opacity: d.opacity,
    depthWrite: d.opacity >= 0.85,
    bumpMap: d.bump != null ? pack.maps[d.bump] : null,
    bumpScale: (d.amount ?? 0) * 0.462,
  })
  if (d.glow) {
    m.emissive.copy(tint)
    m.emissiveMap = m.map
    m.emissiveIntensity = Math.min(
      kind === 'light' ? 4 : 1.74,
      d.glow * (outside ? 0.3 : kind === 'leaf' ? 0.136 : 0.712),
    )
    if (outside) m.color.setRGB(0.05, 0.05, 0.05)
  }
  m.forceSinglePass = true
  // Similar toe and saturation to the medium high contrast display transform in the Blender sources.
  m.onBeforeCompile = (shader) => {
    shader.fragmentShader = shader.fragmentShader.replace(
      '#include <tonemapping_fragment>',
      `
      #include <tonemapping_fragment>
      vec3 pigment = max(vec3(0.),gl_FragColor.rgb);
      float neutral = dot(pigment, vec3(.2126,.7152,.0722));
      gl_FragColor.rgb = min(vec3(1.), .24*pow(max(vec3(0.),mix(vec3(neutral),pigment,1.113))/.24,vec3(1.235)));
    `,
    )
  }
  m.name = key
  return m
}
