// Spread nearby markers only when their screen-space hit targets overlap.
export function avoidOverlap(points, host) {
  const w = host.clientWidth,
    h = host.clientHeight
  if (!w || !h) return
  const gap = w < 380 ? 17 : 22
  const pins = Object.values(points)
  for (let n = 0; n < 4; n++)
    for (let i = 0; i < pins.length; i++)
      for (let j = i + 1; j < pins.length; j++) {
        const a = pins[i],
          b = pins[j]
        const dx = ((b[0] - a[0]) * w) / 100,
          dy = ((b[1] - a[1]) * h) / 100
        const d = Math.hypot(dx, dy)
        if (d >= gap) continue
        const move = (gap - d) * 0.5 * 100
        const x = ((d ? dx / d : 1) * move) / w,
          y = ((d ? dy / d : 0) * move) / h
        a[0] -= x
        a[1] -= y
        b[0] += x
        b[1] += y
      }
}
