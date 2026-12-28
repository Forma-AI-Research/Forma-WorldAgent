import React, { useState, useRef, useEffect } from 'react'
import {
  ChevronDown,
  CodeXml,
  Maximize2,
  MousePointer2,
  Paintbrush,
  SlidersHorizontal,
  RotateCcw,
} from 'lucide-react'
import scenes from './inspector-data.json'
import records from './repairs.json'
import './methods.css'

const cases = {
  entryDoor: {
    name: 'Entry Door Finish',
    icon: Paintbrush,
    title: 'Local Solve',
    copy: 'The door is too dark. A local finish adjustment brings it closer to the blue-gray paint in the photo without another model call.',
    // Focus on the same physical object in each 4:3 frame. The images themselves stay untouched.
    views: [
      [50.4, 42.3, 1.54],
      [50.5, 42.7, 1.54],
      [50.5, 42.7, 1.54],
    ],
  },
  floorLamp: {
    name: 'Reading Corner Lighting',
    icon: SlidersHorizontal,
    title: 'Parameter Tuning',
    copy: 'The wall behind the chair is too bright. The agent dims the lamp and lowers exposure by 0.96 EV to reveal the wood grain.',
    views: [
      [29.5, 39.8, 1.7],
      [29.5, 39.8, 1.7],
      [34.5, 39.8, 1.7],
    ],
  },
  dryer: {
    name: 'Laundry Room Dryer',
    icon: CodeXml,
    title: 'Module Rebuild',
    copy: 'The dryer sticks out past the washer. The agent rewrites the dryer module to fit both machines beneath the same counter.',
    views: [
      [55.8, 61.3, 1.84],
      [53, 63.6, 1.84],
      [57.4, 63.6, 1.84],
    ],
  },
}
const stages = ['Original', 'Before', 'After']

function RepairImage({ example, stage }) {
  const item = cases[example]
  const [x, y, zoom] = item.views[stage]
  const label = stages[stage]
  const file = label.toLowerCase() + (stage === 0 ? '.jpg' : '.webp')
  return (
    <span className="repairFrame">
      <img
        src={'./method/' + example + '-' + file}
        alt={item.name + ' · ' + (stage === 0 ? 'Original photo' : label + ' repair')}
        loading="lazy"
        style={{
          transform: `translate(${50 - x * zoom}%, ${50 - y * zoom}%) scale(${zoom})`,
        }}
      />
    </span>
  )
}

function Repair({ Overlay }) {
  const [example, select] = useState(records[0].module)
  const [zoom, expand] = useState(null)
  const item = cases[example]
  const opened = zoom !== null
  useEffect(() => {
    if (!opened) return
    const step = (e) => {
      if (e.key !== 'ArrowRight' && e.key !== 'ArrowLeft') return
      e.preventDefault()
      const offset = e.key === 'ArrowRight' ? 1 : -1
      expand((i) => (i + offset + stages.length) % stages.length)
    }
    window.addEventListener('keydown', step)
    return () => window.removeEventListener('keydown', step)
  }, [opened])
  return (
    <div className="lesson adaptive">
      <div className="repairTop">
        <div>
          <div className="eyebrow sectionLabel">
            <b>03</b> <i /> Method · Model Cost
          </div>
          <h2><em>Constraint-Guided</em> Adaptive Repair</h2>
        </div>
        <div className="routes" role="group" aria-label="Repair examples">
          {records.map(({ module, level }) => {
            const { icon: Icon, title } = cases[module]
            return (
              <button key={module} aria-pressed={module === example} onClick={() => select(module)}>
                <span className="repairCode">
                  <Icon size={17} aria-hidden="true" />
                  <span className="repairLevel">L{level}</span>
                </span>
                <span>{title}</span>
              </button>
            )
          })}
        </div>
      </div>
      <div className="repairIntro" aria-live="polite">
        <h3>{item.name}</h3>
        <p>{item.copy}</p>
      </div>
      <div key={example} className="repairGrid" role="group" aria-label={item.name + ' comparison'}>
        {stages.map((label, stage) => (
          <button
            key={label}
            className="repairView"
            onClick={() => expand(stage)}
            aria-label={'Enlarge ' + label.toLowerCase() + ' image'}
          >
            <RepairImage {...{ example, stage }} />
            <span className="repairLabel">{label}</span>
            <span className="repairExpand">
              <Maximize2 size={16} />
            </span>
          </button>
        ))}
      </div>
      {opened && (
        <Overlay title={item.name} close={() => expand(null)}>
          <div className="repairZoom">
            <RepairImage example={example} stage={zoom} />
            <div role="group" aria-label="Comparison image" className="repairStages">
              {stages.map((label, i) => (
                <button key={label} aria-pressed={zoom === i} onClick={() => expand(i)}>
                  {label}
                </button>
              ))}
            </div>
          </div>
        </Overlay>
      )}
    </div>
  )
}

// Use exactly the same assemblies, support links and joints as Properties.
const apartment = scenes.E2
const nodes = Object.keys(apartment.groups)
const defaultSeed = 'table'
// Only the Build Time example checks neighbouring clearances and the fit of an
// edited component in its host. Checks do not trigger downstream reassembly.
const clearances = [
  ['table', 'sofa'],
  ['nest', 'sofa'],
  ['side', 'terrace'],
]
const idx = (name) => nodes.indexOf(name)
export function impact(seed) {
  const scope = nodes.map(() => 0)
  const parents = new Map()
  const queue = [seed]
  scope[idx(seed)] = 3
  for (const key of queue) {
    for (const [from, to] of apartment.edges) {
      if (from !== key || scope[idx(to)]) continue
      scope[idx(to)] = 2
      parents.set(to, key)
      queue.push(to)
    }
  }
  function check(key) {
    if (scope[idx(key)]) return
    scope[idx(key)] = 1
    parents.set(key, seed)
  }
  for (const [a, b] of clearances) {
    if (a === seed) check(b)
    if (b === seed) check(a)
  }
  for (const [host, part] of apartment.edges) {
    if (part === seed && host !== 'shell') check(host)
  }
  return { scope, parents }
}
const legend = ['Reuse', 'Recheck', 'Reassemble', 'Rebuild']
const hues = ['#c7d2e1', '#ffb14e', '#24d7bb', '#397bff']
const modules = {
  table: [
    'Tea table',
    'The agent refits both drawers to the new table and checks the gap between the table and the sofa.',
  ],
  left: [
    'Left drawer',
    'The agent checks that the new drawer fits the left opening and slides freely. The right drawer stays in place.',
  ],
  right: [
    'Right drawer',
    'The agent checks that the new drawer fits the right opening and slides freely. The left drawer stays in place.',
  ],
  sofa: [
    'Sofa',
    'The agent replaces the cushions and throw on the sofa, then checks the gaps to the tea table and nest tables.',
  ],
  cushions: ['Cushions', 'The agent checks how the new cushions sit against the sofa back. The throw stays in place.'],
  throw: ['Throw', 'The agent checks how the new throw drapes over the sofa seat and front edge.'],
  nest: ['Nest tables', 'The agent checks the gap between the nest tables and the arm of the sofa.'],
  side: [
    'End table',
    'The agent places the journals back on the lower shelf and checks clearance for the sliding terrace doors.',
  ],
  books: ['Journals', 'The agent checks that the new stack of journals fits on the lower shelf of the end table.'],
  terrace: ['Terrace', 'The agent checks that the sliding terrace doors clear the end table throughout their travel.'],
  shell: [
    'Room',
    'Changing the floor and walls affects every module. The agent refits the doors and furniture, then places their parts and accessories.',
  ],
}
// Visible surfaces in the E2 cutaway, in percent of the shared render frame.
const coords = {
  shell: [22, 38],
  nest: [24.4, 55.3],
  sofa: [43.3, 52.3],
  table: [50, 64.6],
  side: [65.5, 46.1],
  terrace: [83.5, 47],
  cushions: [35.9, 48.4],
  throw: [52.2, 51.9],
  left: [50.4, 73.35],
  right: [58.9, 70.6],
  books: [69.4, 52.95],
}
// Decode Blender's object-index pass once. The pass and the render share the same camera.
function objectMap(image) {
  const c = document.createElement('canvas')
  c.width = image.naturalWidth
  c.height = image.naturalHeight
  const ctx = c.getContext('2d')
  ctx.drawImage(image, 0, 0)
  const pixels = ctx.getImageData(0, 0, c.width, c.height).data
  const ids = new Uint8Array(c.width * c.height)
  // The Blender ID pass uses 12 red-channel values per module, with no color transform.
  for (let i = 0; i < ids.length; i++) {
    const id = Math.round(pixels[i * 4] / 12)
    if (pixels[i * 4 + 3] > 128 && id <= nodes.length) ids[i] = id
  }
  return { ids, w: c.width, h: c.height }
}
function Assembly() {
  const [seed, setSeed] = useState(defaultSeed)
  const [map, save] = useState(null)
  const canvas = useRef(null)
  const { scope, parents } = impact(seed),
    active = idx(seed)
  const counts = legend.map((_, r) => scope.filter((level) => level === r).length)
  useEffect(() => {
    let valid = true
    const img = new Image()
    img.onload = () => {
      if (valid) save(objectMap(img))
    }
    img.src = './method/apartment-ids.png'
    return () => {
      valid = false
    }
  }, [])
  useEffect(() => {
    if (!map) return
    const ctx = canvas.current.getContext('2d')
    const buffer = ctx.createImageData(map.w, map.h),
      out = new Uint32Array(buffer.data.buffer)
    const ink = scope.map((v) => {
      const [r, g, b] = hues[v]
        .slice(1)
        .match(/../g)
        .map((s) => parseInt(s, 16))
      return r | (g << 8) | (b << 16) | ([0, 152, 164, 148][v] << 24)
    })
    for (let i = 0; i < out.length; i++) if (map.ids[i]) out[i] = ink[map.ids[i] - 1]
    ctx.putImageData(buffer, 0, 0)
  }, [map, seed])
  function pick(e) {
    if (!map) return
    const r = canvas.current.getBoundingClientRect()
    const x = Math.floor(((e.clientX - r.left) / r.width) * map.w),
      y = Math.floor(((e.clientY - r.top) / r.height) * map.h)
    const node = nodes[map.ids[x + y * map.w] - 1]
    if (node) setSeed(node)
  }
  return (
    <div id="build-time" className="lesson incremental">
      <div className="lessonText">
        <div className="eyebrow sectionLabel">
          <b>04</b> <i /> Method · Build Time
        </div>
        <h2>
          <em>Dependency-Guided</em> <span>Incremental Reconstruction</span>
        </h2>
        <p>
          Change one object and follow its dependencies. The agent rebuilds only the modules that need new
          geometry.
        </p>
        <div className="editPanel">
          <label htmlFor="changeSeed">Edit module</label>
          <div className="seed">
            <select id="changeSeed" value={seed} onChange={(e) => setSeed(e.target.value)}>
              {Object.entries(modules).map(([key, [name]]) => (
                <option key={key} value={key}>
                  {name}
                </option>
              ))}
            </select>
            <ChevronDown size={16} />
          </div>
        </div>
        <div className="impactInfo" aria-live="polite">
          <div className="scopebar" aria-hidden="true">
            {[3, 2, 1, 0].map((i) => (
              <i
                key={i}
                style={{ background: hues[i], width: (100 * counts[i]) / nodes.length + '%' }}
              />
            ))}
          </div>
          <div className="scopekey">
            {[3, 2, 1, 0].map((i) => (
              <div key={i}>
                <i style={{ background: hues[i] }} />
                {legend[i]} <strong>{counts[i]}</strong>
              </div>
            ))}
          </div>
          <p key={seed}>{modules[seed][1]}</p>
        </div>
      </div>
      <figure className="assembly">
        <div className="drawing">
          <div className="drawingTop">
            <span>
              <MousePointer2 size={15} /> Select an object
            </span>
            <button
              aria-label="Reset dependency selection"
              title="Reset selection"
              onClick={() => setSeed(defaultSeed)}
            >
              <RotateCcw size={16} />
            </button>
          </div>
          <div className="diagram">
            <img
              alt="City Apartment cutaway with a sofa, side tables and two open drawers in the tea table"
              src="./method/apartment.webp"
              loading="lazy"
            />
            <canvas ref={canvas} aria-hidden="true" width={map?.w || 1} height={map?.h || 1} onClick={pick} />
            <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
              {nodes.map((k, i) => {
                if (scope[i] === 0 || i === active) return null
                const [sx, sy] = coords[parents.get(k)] ?? coords[seed],
                  [x, y] = coords[k]
                return (
                  <path
                    key={seed + k}
                    d={`M${sx},${sy} Q${sx},${(sy + y) / 2} ${x},${y}`}
                    stroke={hues[scope[i]]}
                  />
                )
              })}
            </svg>
            {nodes.map((k, i) => {
              const [x, y] = coords[k]
              return (
                <button
                  key={k}
                  title={modules[k][0]}
                  aria-label={'Edit ' + modules[k][0]}
                  aria-pressed={seed === k}
                  className={
                    'partDot rank' +
                    scope[i] +
                    (k === 'table'
                      ? ' labelLeft'
                      : ['left', 'right', 'books', 'nest'].includes(k)
                        ? ' labelDown'
                        : '')
                  }
                  style={{ left: x + '%', top: y + '%', '--rank': hues[scope[i]] }}
                  onClick={() => setSeed(k)}
                >
                  <span />
                  <b>{modules[k][0]}</b>
                </button>
              )
            })}
          </div>
        </div>
        <figcaption className="caption">
          City Apartment · Select any of the {nodes.length} modules to trace its dependencies.
        </figcaption>
      </figure>
    </div>
  )
}
export default function Methods({ Overlay }) {
  return (
    <section id="method">
      <div className="wrap content">
        <Repair Overlay={Overlay} />
        <Assembly />
      </div>
    </section>
  )
}
