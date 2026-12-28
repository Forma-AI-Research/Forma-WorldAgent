import React, { useEffect, useRef, useState } from 'react'
import {
  ArrowLeft,
  Play,
  Square,
  Box,
  LocateFixed,
  ChevronRight,
  GitFork,
  MousePointer2,
  RotateCcw,
  SlidersHorizontal,
} from 'lucide-react'
import scenes from './inspector-data.json'
import stills from './inspector-stills.json'
import rooms from './demo15/rooms.json'
import { avoidOverlap } from './inspectionPins.js'
import './inspector.css'

const demos = [
  {
    id: 'E2',
    rows: [
      ['shell'],
      ['nest', 'sofa', 'table', 'side', 'terrace'],
      ['cushions', 'throw', 'left', 'right', 'books'],
    ],
    sequence: ['left', 'right', 'cushions', 'terrace', 'books'],
  },
  {
    id: 'M2',
    rows: [
      ['cabinets', 'drawers', 'window', 'entry'],
      ['shell'],
      ['steamer', 'washer', 'dryer', 'sink'],
      ['washDoor', 'dryDoor', 'faucet'],
    ],
    sequence: ['washDoor', 'drawers', 'dryDoor', 'faucet', 'cabinets'],
  },
  {
    id: 'C2',
    rows: [
      ['seating', 'tables', 'palm'],
      ['shell'],
      ['cube', 'hearth', 'bay'],
      ['lid', 'stove', 'mantel', 'curtains', 'transom'],
      ['door', 'pan'],
    ],
    sequence: ['door', 'pan', 'lid', 'curtains', 'transom'],
  },
].map((demo) => {
  const room = rooms.find((item) => item.id === demo.id)
  const base = './inspector/' + room.id + '-'
  return { ...demo, name: room.title, thumb: base + 'thumb.webp?v=' + room.version }
})
const names = {
  shell: 'Room',
  nest: 'Nest tables',
  sofa: 'Sofa',
  table: 'Tea table',
  side: 'End table',
  terrace: 'Terrace',
  cushions: 'Cushions',
  throw: 'Throw',
  left: 'Left drawer',
  right: 'Right drawer',
  books: 'Journals',
  cabinets: 'Cabinets',
  drawers: 'Drawers',
  window: 'Window',
  entry: 'Door',
  steamer: 'Steamer',
  washer: 'Washer',
  dryer: 'Dryer',
  sink: 'Sink',
  washDoor: 'Washer door',
  dryDoor: 'Dryer door',
  faucet: 'Faucet',
  seating: 'Seating',
  tables: 'Tables',
  palm: 'Palm',
  cube: 'Ottoman',
  hearth: 'Fireplace',
  bay: 'Bay window',
  lid: 'Lid',
  stove: 'Stove',
  mantel: 'Mantel',
  curtains: 'Curtains',
  transom: 'Transoms',
  door: 'Stove door',
  pan: 'Ash pan',
}
const relations = { support: 'Support', wall: 'Wall mount', joint: 'Joint', adjacent: 'Adjacent' }
const position = ([x, y]) => ({ left: x + '%', top: y + '%' })
function rowsFor(selected, edges) {
  const parents = [],
    children = [],
    neighbors = []
  for (const [a, b, type] of edges) {
    if (type === 'adjacent') neighbors.push(a === selected ? b : a)
    else if (a === selected) children.push(b)
    else parents.push(a)
  }
  if (children.length > 5) parents.push(...children.splice(0, Math.floor(children.length / 2)))
  return [parents, [neighbors[0], selected, neighbors[1]].filter(Boolean), children].filter(
    (row) => row.length,
  )
}
function layout(rows) {
  const coords = {}
  rows.forEach((row, i) => {
    const y = 50 + (i - (rows.length - 1) / 2) * Math.min(34, 80 / Math.max(1, rows.length - 1))
    row.forEach((key, j) => {
      const x = 50 + (j - (row.length - 1) / 2) * Math.min(100 / row.length, 32)
      coords[key] = [x, y]
    })
  })
  if (rows.length === 5) {
    coords.door[0] = 18
    coords.pan[0] = 42
  }
  return coords
}

function Links({ points, edges, diagram = false }) {
  return (
    <svg
      className={diagram ? 'graphEdges' : 'roomEdges'}
      viewBox="0 0 100 100"
      preserveAspectRatio="none"
      aria-hidden="true"
    >
      {edges.map(([a, b, type]) => {
        const [x, y] = points[a],
          [u, v] = points[b]
        const mid = (y + v) / 2
        const bend = Math.sign(v - y) * Math.min(5, Math.abs(y - v) / 6)
        const curve = diagram
          ? y === v
            ? `L${u} ${v}`
            : `C${x} ${mid + bend} ${u} ${mid - bend} ${u} ${v}`
          : `Q${(x + u) / 2 + (v - y) * 0.13} ${mid - (u - x) * 0.09} ${u} ${v}`
        return <path key={a + '-' + b} className={'rel-' + type} d={`M${x} ${y} ${curve}`} />
      })}
    </svg>
  )
}

function Diagram({ demo, edges, selected, hover, events, reset }) {
  const rows = selected ? rowsFor(selected, edges) : demo.rows
  const points = layout(rows)
  return (
    <div className="depGraph">
      <div className="depBar">
        <h3>
          <GitFork />
          Scene Dependency Graph
        </h3>
        {selected && (
          <button onClick={reset} className="allObjects">
            <ArrowLeft size={14} />
            Full graph
          </button>
        )}
      </div>
      <div
        className={rows.length > 4 ? 'graphSpace dense' : 'graphSpace'}
        aria-label="Object connections"
        role="group"
      >
        <Links points={points} edges={edges} diagram />
        {rows.map((row) =>
          row.map((k) => (
            <button
              key={k}
              style={position(points[k])}
              className={
                'depNode' +
                (k === hover ? ' hovering' : '') +
                (k === 'shell' ? ' depRoot' : '') +
                (row.length > 4 ? ' smallNode' : '')
              }
              aria-pressed={selected === k}
              {...events(k)}
            >
              {names[k]}
            </button>
          )),
        )}
      </div>
      <div className="depKey">
        {Object.entries(relations)
          .filter(([type]) => edges.some((e) => e[2] === type))
          .map(([type, title]) => (
            <span key={type}>
              <i className={'rel-' + type} />
              {title}
            </span>
          ))}
      </div>
    </div>
  )
}

// A still of the same camera keeps the markers usable without WebGL.
function StillScene({ demo, edges, selected, hover, events, reset }) {
  const host = useRef(null)
  const [points, setPoints] = useState(stills[demo.id])
  useEffect(() => {
    const el = host.current
    const resize = new ResizeObserver(() => {
      const next = structuredClone(stills[demo.id])
      avoidOverlap(next, el)
      setPoints(next)
    })
    resize.observe(el)
    return () => resize.disconnect()
  }, [demo.id])
  return (
    <figure className="roomPlate" aria-label={demo.name + ' assembled view'}>
      <div className="plateTools">
        <span>
          <Box size={16} />
          Scene view
        </span>
        <button className="icon" title="Show all objects" aria-label="Reset object selection" onClick={reset}>
          <RotateCcw />
        </button>
      </div>
      <div
        className="plateArt"
        ref={host}
        onClick={(e) => {
          if (!e.target.closest('button')) reset()
        }}
      >
        <img
          loading="lazy"
          src={'./inspector/' + demo.id + '.png'}
          alt={demo.name + ' with assembled furniture'}
        />
        <Pins {...{ selected, points, edges, hover, events }} />
      </div>
      <figcaption>
        <MousePointer2 size={15} />
        {selected ? (
          <>
            <b>{names[selected]}</b> · Tap the background to reset.
          </>
        ) : (
          'Select an object to trace its connections.'
        )}
      </figcaption>
    </figure>
  )
}

function Pins({ selected, points, edges, hover, events }) {
  return (
    <>
      {selected && <Links key={selected} points={points} edges={edges} />}
      {Object.entries(points).map(([k, coords]) => {
        const linked = selected && edges.find(([a, b]) => a === k || b === k)
        return (
          <button
            key={k}
            className={
              'roomPin' +
              (k === hover ? ' hovering' : '') +
              (linked ? ' linked rel-' + linked[2] : '') +
              (selected && !linked ? ' quiet' : '')
            }
            style={position(coords)}
            aria-label={'Inspect ' + names[k]}
            aria-pressed={selected === k}
            {...events(k)}
          >
            <i />
            {(hover === k || (!hover && selected === k)) && (
              <span className={coords[1] < 17 ? 'below' : ''}>{names[k]}</span>
            )}
          </button>
        )
      })}
    </>
  )
}

function SpatialView(props) {
  const { demo, scene, selected, hover, selection, events, edges, setHover, pick, measure } = props
  const host = useRef(null)
  const [view, ready] = useState(null)
  const [points, setPoints] = useState(null)
  const [failed, fail] = useState(false)
  const playing = selection.step != null
  const playStep = React.useCallback(
    (index) => {
      const key = demo.sequence[index]
      if (key) pick(key, undefined, index)
      else pick(null)
    },
    [demo, pick],
  )
  const [markers, show] = useState(true)
  useEffect(() => {
    const controller = new AbortController()
    const target = host.current
    const fallback = () => {
      if (!controller.signal.aborted) {
        fail(true)
        measure(null)
        controller.abort()
      }
    }
    const observer = new IntersectionObserver(
      async ([entry]) => {
        if (!entry.isIntersecting) return
        observer.disconnect()
        try {
          const { createInspection } = await import('./inspection3d.js')
          const api = await createInspection(
            target,
            demo.id,
            scene,
            { points: setPoints, pick, hover: setHover, measure, fallback },
            controller.signal,
          )
          if (!controller.signal.aborted) ready(api)
        } catch (err) {
          if (!controller.signal.aborted) {
            console.warn('3D view unavailable', err)
            fallback()
          }
        }
      },
      { rootMargin: '480px' },
    )
    observer.observe(target)
    return () => {
      observer.disconnect()
      controller.abort()
    }
  }, [demo, scene, pick, setHover, measure])
  useEffect(() => {
    if (!view || failed) return
    view.activate(selection.part, playing)
    if (!playing) return
    // Let the user take over from either the model or the graph at any step.
    const timer = window.setTimeout(() => playStep(selection.step + 1), 1900)
    return () => window.clearTimeout(timer)
  }, [selection, view, failed, playing, playStep])
  useEffect(() => {
    if (!playing || failed) return
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting) pick(null)
    })
    observer.observe(host.current)
    return () => observer.disconnect()
  }, [playing, failed, pick])
  useEffect(() => {
    if (!failed) view?.hover(hover)
  }, [hover, view, failed])
  if (failed) return <StillScene {...props} />
  function reset() {
    view?.reset()
    show(true)
    pick(null)
  }
  return (
    <figure className="roomPlate liveRoom" aria-label={demo.name + ' interactive 3D view'}>
      <div className="plateTools">
        <span>
          <Box size={16} />
          Interactive 3D
        </span>
        <div>
          <button
            type="button"
            className="playScene"
            aria-pressed={playing}
            disabled={!view || !points}
            onClick={() => (playing ? pick(null) : playStep(0))}
          >
            {playing ? <Square fill="currentColor" size={11} /> : <Play fill="currentColor" size={12} />}
            {playing ? 'Stop demo' : 'Play demo'}
          </button>
          <button
            type="button"
            className="icon"
            aria-label="Show object markers"
            title={markers ? 'Hide markers' : 'Show markers'}
            aria-pressed={markers}
            onClick={() => show(!markers)}
          >
            <LocateFixed />
          </button>
          <button
            type="button"
            className="icon"
            aria-label="Reset 3D view"
            title="Reset camera and objects"
            onClick={reset}
          >
            <RotateCcw />
          </button>
        </div>
      </div>
      <div className="plateArt">
        <div className="roomViewport" ref={host} />
        {!points && <img loading="lazy" src={'./inspector/' + demo.id + '.png'} alt="" />}
        {points && markers && <Pins {...{ points, selected, edges, hover, events }} />}
      </div>
      <figcaption>
        <MousePointer2 size={15} />
        {!points ? (
          'Loading 3D scene…'
        ) : playing ? (
          <>
            <b>{names[selected]}</b>{' '}
            <span
              className="demoSteps"
              aria-label={'Step ' + (selection.step + 1) + ' of ' + demo.sequence.length}
            >
              {demo.sequence.map((k, i) => (
                <i key={k} data-current={i === selection.step} />
              ))}
            </span>
          </>
        ) : selected === 'shell' ? (
          'Select a room object to see it move.'
        ) : selected ? (
          <>
            <b>{names[selected]}</b> · Click again to reverse. Drag to orbit.
          </>
        ) : (
          'Click an object to interact. Drag to orbit.'
        )}
      </figcaption>
    </figure>
  )
}

function OverviewTable({ scene, events, hover }) {
  const list = Object.entries(scene.groups)
    .filter(([k]) => k !== 'shell')
    .map(([k, keys]) => {
      const items = keys.map((key) => scene.bodies[key])
      return {
        k,
        material: items[0].materials[0],
        mass: items.reduce((sum, b) => sum + (b.mass ?? 0), 0),
        joints: items.filter((b) => b.joint).length,
        colliders: items.reduce((sum, b) => sum + b.colliders, 0),
      }
    })
    .sort((a, b) => b.mass - a.mass)
  return (
    <div className="objectTable">
      <div>
        <span>Object</span>
        <span title="Main material of the default part">Material</span>
        <span>Mass (kg)</span>
        <span>Colliders</span>
        <span>Joints</span>
      </div>
      {list.map(({ k, material, mass, joints, colliders }) => (
        <button key={k} className={hover === k ? 'hovering' : ''} {...events(k)}>
          <strong>{names[k]}</strong>
          <span>{material}</span>
          <span>{mass ? +mass.toFixed(3) : 'Fixed'}</span>
          <span>{colliders}</span>
          <span>{joints}</span>
          <ChevronRight size={14} />
        </button>
      ))}
    </div>
  )
}

function PartDetails({ body, selected, reading }) {
  const [tab, change] = useState('Body')
  const { joint, mass, size, colliders } = body
  const material = ['Material', body.materials.join(' · ')]
  const tabs = ['Body', 'Contact', ...(joint ? ['Joint'] : [])]
  const motion = joint
    ? joint.slide
      ? 'Prismatic'
      : joint.lo === null
        ? 'Continuous'
        : 'Revolute'
    : mass
      ? 'Free body'
      : 'Fixed'
  const unit = joint?.slide ? ' m' : '°'
  const details = {
    Body: [
      ['Motion', motion],
      ['Mass', mass != null ? mass + ' kg' : 'Fixed'],
      material,
      ['Colliders', colliders],
      ...(body.center ? [['Local center of mass', body.center.join(' / ') + ' mm']] : []),
      ...(size ? [['Size · X × Y × Z', size.join(' × ') + ' mm']] : []),
    ],
    Contact: [
      material,
      ['Static friction', body.static],
      ['Dynamic friction', body.dynamic],
      ['Restitution', body.bounce],
      ['Colliders', colliders],
    ],
    Joint: joint && [
      ['Type', motion],
      ['Local axis', joint.axis.join(' / ')],
      ['Limits', joint.hi === null ? 'Continuous' : joint.lo + unit + ' to ' + joint.hi + unit],
      ['Drive limit', joint.effort + ' ' + (joint.slide ? 'N' : 'N·m')],
      ['Drive damping', joint.damping + ' ' + (joint.slide ? 'N·s/m' : 'N·m·s/°')],
    ],
  }
  return (
    <div className="physicalDetail" aria-live="polite">
      <div className="depTabs">
        <strong>{names[selected]}</strong>
        {tabs.map((t) => (
          <button key={t} aria-pressed={tab === t} onClick={() => change(t)}>
            {t}
          </button>
        ))}
      </div>
      {reading && (
        <div className="motionReadout">
          <span>
            {reading.group !== selected ? names[reading.group] + ' · ' : ''}
            {reading.kind}
          </span>
          <div>
            <i style={{ width: 100 * reading.ratio + '%' }} />
          </div>
          <output>{reading.value}</output>
        </div>
      )}
      <dl>
        {details[tab].map(([k, v]) => (
          <div key={k}>
            <dt>{k}</dt>
            <dd>{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  )
}

function ObjectInspector({ demo }) {
  const scene = scenes[demo.id]
  const [selection, choose] = useState({ key: null, part: null })
  const { key: selected, part } = selection
  const [reading, measure] = useState(null)
  const [hover, setHover] = useState(null)
  const edges = React.useMemo(
    () => (selected ? scene.edges.filter(([a, b]) => a === selected || b === selected) : scene.edges),
    [selected, scene],
  )
  const keys = scene.groups[selected] ?? []
  const pick = React.useCallback(
    (k, body, step = null) => {
      choose({ key: k, step, part: body ?? scene.groups[k]?.[0] ?? null })
      measure(null)
      setHover(null)
    },
    [scene],
  )
  const reset = () => pick(null)
  const events = (k) => ({
    onClick: () => pick(k, k === selected ? part : null),
    onPointerEnter: (e) => {
      if (e.pointerType !== 'touch') setHover(k)
    },
    onPointerLeave: () => setHover(null),
    onFocus: () => setHover(k),
    onBlur: () => setHover(null),
  })
  const shared = { demo, scene, edges, selected, hover, events, reset }
  return (
    <div
      className="depBoard"
      onKeyDown={(e) => {
        if (e.key === 'Escape') reset()
      }}
    >
      <SpatialView {...shared} {...{ part, setHover, pick, measure, selection }} />
      <div className="depInfo">
        <Diagram {...shared} />
        <div className="physical">
          <div className="depBar">
            <h3>
              <SlidersHorizontal />
              Physical Properties
            </h3>
            {!selected ? (
              <span>By object</span>
            ) : keys.length > 1 ? (
              <select aria-label="Object part" value={part} onChange={(e) => pick(selected, e.target.value)}>
                {keys.map((key) => (
                  <option key={key} value={key}>
                    {scene.bodies[key].label}
                  </option>
                ))}
              </select>
            ) : null}
          </div>
          {part ? (
            <PartDetails key={part} reading={reading} selected={selected} body={scene.bodies[part]} />
          ) : (
            <OverviewTable {...shared} />
          )}
        </div>
      </div>
    </div>
  )
}

export default function Inspector() {
  const [demo, set] = useState(demos[0])
  return (
    <section id="dependencies" aria-labelledby="depTitle">
      <div className="wrap content">
        <div className="depHeading">
          <div>
            <div className="eyebrow sectionLabel">
              <b>02</b> <i /> Properties
            </div>
            <h2 id="depTitle">
              <span>Scene Dependency Graph</span> <em>&amp; Physical Properties</em>
            </h2>
          </div>
          <div className="roomChoices" role="group" aria-label="Choose a room">
            {demos.map((item) => (
              <button key={item.id} aria-pressed={demo === item} onClick={() => set(item)}>
                <img loading="lazy" alt="" src={item.thumb} />
                {item.name}
              </button>
            ))}
          </div>
        </div>
        <ObjectInspector key={demo.id} demo={demo} />
      </div>
    </section>
  )
}
