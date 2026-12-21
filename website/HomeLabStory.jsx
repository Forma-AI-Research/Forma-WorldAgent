import React, { memo, useEffect, useRef, useState } from 'react'
import layout from './story-layout.json'

export const ramp = (p, start, end) => Math.max(0, Math.min(1, (p - start) / (end - start)))
export const smooth = (p, start, end) => {
  const x = ramp(p, start, end)
  return x * x * (3 - 2 * x)
}

// Each entry is one camera pass, in compositing order. Independent start/end
// times let the next object arrive while the previous one is settling.
const order = [
  ['CornerStudy', 0.38, 0.455],
  ['ColdStorage', 0.41, 0.48],
  ['Sideboard', 0.245, 0.323],
  ['Microwave', 0.302, 0.37],
  ['Caddy', 0.346, 0.399],
  ['FoamPad', 0.358, 0.409],
  ['ReturnUnit', 0.275, 0.348],
  ['Instructions', 0.322, 0.377],
  ['HandController', 0.334, 0.389],
  ['DeskSeat_Base', 0.445, 0.508],
  ['ValetStand', 0.474, 0.539],
  ['FloorBrush', 0.496, 0.55],
  ['Daybed', 0.51, 0.584],
  ['Mattress', 0.537, 0.601],
  ['Backrest_West', 0.552, 0.612],
  ['Backrest_East', 0.567, 0.627],
  ['Pillow_West', 0.582, 0.64],
  ['Pillow_East', 0.599, 0.656],
  ['Near_Base', 0.615, 0.691],
  ['Dock', 0.648, 0.715],
  ['MobileBase', 0.675, 0.756],
]

function rect(x, y, w, h, width, height) {
  return {
    left: (x / width) * 100 + '%',
    top: (y / height) * 100 + '%',
    width: (w / width) * 100 + '%',
    height: (h / height) * 100 + '%',
  }
}
function tile(x, y, w, h, width, height) {
  return {
    backgroundPosition: (100 * x) / (width - w) + '% ' + (100 * y) / (height - h) + '%',
    backgroundSize: (100 * width) / w + '% ' + (100 * height) / h + '%',
  }
}

// Each lighting pass sees only the bodies already on screen at that point.
const lighting = ['ReturnUnit', 'ColdStorage', 'DeskSeat_Base', 'FloorBrush', 'Daybed', 'Near_Base']
const layers = order.map(([name, start, end]) => {
  const [x, y, w, h, u, v] = layout.objects[name]
  const object = { ...rect(x, y, w, h, 2048, 1536), ...tile(u, v, w, h, ...layout.atlas) }
  return { name, start, end, object }
})

function Plate({ src, alt = '', opacity }) {
  const base = './homelab/story/' + src
  return (
    <img
      src={base + '.webp'}
      srcSet={base + '-sm.webp 1024w, ' + base + '.webp 2048w'}
      sizes="(max-width: 680px) 100vw, (max-aspect-ratio: 4/3) 133vh, 100vw"
      alt={alt}
      style={{ opacity }}
    />
  )
}

export const Assembly = memo(function Assembly({ p }) {
  return (
    <>
      <Plate src="0" />
      {lighting.map((name) => {
        const { start, end } = layers.find((layer) => layer.name === name)
        return (
          <Plate
            key={name}
            src={'light-' + name}
            opacity={smooth(p, start + (end - start) * 0.48, end + 0.004)}
          />
        )
      })}
      {layers.map(({ name, start, end, object }) => {
        const progress = ramp(p, start, end)
        const lift = (1 - progress) ** 3
        return (
          <div
            key={name}
            className="roomObject"
            data-object={name}
            style={{
              ...object,
              opacity: smooth(p, start, end),
              transform: lift > 0 ? 'translateY(-' + lift * 3.5 + 'cqw)' : 'none',
            }}
          />
        )
      })}
      <Plate src="5" alt="HomeLab simulation from the reference camera" opacity={smooth(p, 0.747, 0.78)} />
    </>
  )
})

// Reveal the simulated side only as far as required for the selected object.
// The user's comparison value never changes during a preview.
export function useAction(enabled, split) {
  const [target, select] = useState(null)
  const [progress, set] = useState(0)
  const active = useRef(null)
  useEffect(() => {
    if (!enabled) {
      active.current = null
      select(null)
      set(0)
      return
    }
    if (!target && !active.current) return
    let frame,
      last = performance.now(),
      k = progress
    const update = (now) => {
      const mounting = target && (!active.current || target.id === active.current.id)
      if (mounting) active.current = target
      const dt = Math.min(42, now - last)
      last = now
      k = Math.max(0, Math.min(1, k + dt / (mounting ? 810 : -390)))
      if (k === 0) active.current = null
      set(k)
      if (target ? k < 1 : k > 0) frame = requestAnimationFrame(update)
    }
    frame = requestAnimationFrame(update)
    return () => cancelAnimationFrame(frame)
  }, [target, enabled])
  function preview(id, el) {
    if (!enabled || !id) return select(null)
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const frame = el.parentElement.getBoundingClientRect()
    const viewport = el.closest('.cinema').getBoundingClientRect()
    const x = frame.left + (frame.width * layout.actions[id][0]) / 1600
    select({ id, limit: Math.max(0, ((x - viewport.left - 7) * 100) / viewport.width) })
  }
  const action = enabled && active.current
  const distance = action ? Math.max(0, split - action.limit) : 0
  const edge = split - distance * smooth(progress, 0.13, 0.54)
  const pose = Math.round(20 * smooth(progress, distance ? 0.33 : 0.14, 1))
  return { preview, edge, id: action?.id, pose }
}

export const ActionFrames = memo(function ActionFrames({ id, pose }) {
  return Object.entries(layout.actions).map(([key, region]) => {
    const n = key === id ? pose : 0
    const index = Math.max(0, n - 1)
    return (
      <div
        key={key}
        className="objectAction"
        data-action={key}
        style={{
          ...rect(...region, 1600, 1200),
          opacity: n ? 1 : 0,
          backgroundImage: 'url(./homelab/story/' + key + '.webp)',
          backgroundPosition: (index % 5) * 25 + '% ' + (Math.floor(index / 5) * 100) / 3 + '%',
        }}
      />
    )
  })
})
