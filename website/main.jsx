import React, { useState, useRef, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ArrowUp,
  ChevronLeft,
  Focus,
  RotateCcw,
  X,
  Menu,
  House,
  ArrowRight,
  View,
  RefreshCw,
  Move,
  MoveHorizontal,
} from 'lucide-react'
import '@fontsource-variable/inter/index.css'
import '@fontsource/ibm-plex-mono/latin-400.css'
import './style.css'
import { Story, Overview } from './Story.jsx'
import Methods from './Methods.jsx'
import DemoGallery from './demo15/Gallery.jsx'
import Benchmark from './Benchmark.jsx'
import Applications from './Applications.jsx'
import Inspector from './Inspector.jsx'
const links = [
  ['overview', 'Overview'],
  ['worlds', 'Worlds'],
  ['dependencies', 'Properties'],
  ['method', 'Method'],
  ['results', 'Results'],
  ['applications', 'Applications'],
]
function Header() {
  const [active, set] = useState(''),
    [menu, show] = useState(false)
  useEffect(() => {
    const story = document.getElementById('home')
    const footer = document.querySelector('footer')
    const scroll = () => {
      if (story.getBoundingClientRect().bottom > 105) return set('')
      // A short final section may never reach the header on a tall screen.
      if (footer.getBoundingClientRect().top < innerHeight) return set(links.at(-1)[0])
      const threshold = Math.max(150, innerHeight * 0.2)
      set(links.findLast(([id]) => document.getElementById(id)?.getBoundingClientRect().top < threshold)?.[0] || 'overview')
    }
    scroll()
    const observer = new ResizeObserver(scroll)
    observer.observe(document.querySelector('main'))
    window.addEventListener('scroll', scroll)
    window.addEventListener('resize', scroll)
    return () => {
      observer.disconnect()
      window.removeEventListener('scroll', scroll)
      window.removeEventListener('resize', scroll)
    }
  }, [])
  return (
    <header
      className={!active ? 'overPhoto' : ''}
      onClick={(e) => {
        if (e.target.closest('a')) show(false)
      }}
    >
      <div
        className="nav"
        onKeyDown={(e) => {
          if (e.key === 'Escape') show(false)
        }}
        onBlur={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget)) show(false)
        }}
      >
        <a
          className="homeLink"
          href="#home"
          aria-label="Back to home"
          aria-current={!active ? 'location' : undefined}
        >
          <House size={17} />
        </a>
        <button
          className="menu"
          aria-label="Toggle navigation"
          aria-controls="sections"
          aria-expanded={menu}
          onClick={() => show(!menu)}
        >
          {links.find(([id]) => active === id)?.[1] ?? 'Menu'}
          {menu ? <X size={16} /> : <Menu size={16} />}
        </button>
        <nav id="sections" aria-label="Page sections" className={menu ? 'expanded' : ''}>
          {links.map(([id, label]) => (
            <a key={id} aria-current={active === id ? 'location' : undefined} href={'#' + id}>
              {label}
            </a>
          ))}
        </nav>
      </div>
    </header>
  )
}
function Heading({ num, tag, children, text }) {
  return (
    <div className="heading">
      <div className="eyebrow sectionLabel">
        <b>{num}</b> <i /> {tag}
      </div>
      <h2>{children}</h2>
      {text && <p>{text}</p>}
    </div>
  )
}
function Tabs({ values, value, set }) {
  return (
    <div className="tabs">
      {values.map((x) => (
        <button key={x} aria-pressed={value === x} onClick={() => set(x)}>
          {x}
        </button>
      ))}
    </div>
  )
}
function Worlds() {
  return <DemoGallery Heading={Heading} Tabs={Tabs} Overlay={Overlay} />
}
function Results() {
  return (
    <section id="results" className="tint">
      <div className="wrap content">
        <Heading
          num="05"
          tag="Efficiency & Results"
          text={
            <>
              In this pilot study, we evaluate 30 scenes from{' '}
              <a href="https://huggingface.co/datasets/ShufanSun/harmony/tree/main" target="_blank" rel="noreferrer">
                HARMONY300
              </a>{' '}
              using a single RGB image per scene.
            </>
          }
        >
          Reconstruction Quality And <em>Efficiency</em>
        </Heading>
        <Benchmark Tabs={Tabs} />
      </div>
    </section>
  )
}

function Overlay({ children, close, title, full = false }) {
  const modal = useRef(null)
  useEffect(() => {
    let old = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    modal.current.showModal()
    return () => {
      document.body.style.overflow = old
    }
  }, [])
  return (
    <dialog
      className={full ? 'full' : ''}
      ref={modal}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault()
        close()
      }}
      onClick={(e) => {
        if (e.target === modal.current) close()
      }}
    >
      <div className="inside">
        <div className="between modalTitle">
          <b>{title}</b>
          <button aria-label="Close" onClick={close} className="icon">
            <X />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  )
}
const PartOptions = React.memo(function PartOptions({ groups, label }) {
  return Object.entries(groups).map(([family, parts]) => (
    <optgroup key={family} label={family}>
      {parts.map(({ name, kind }) => (
        <option key={name} value={name}>
          {label(name)} · {kind}
        </option>
      ))}
    </optgroup>
  ))
})

function actionLabel({ name, joint, amount }) {
  if (!joint) return 'Lift & release'
  if (joint.spin) return 'Rotate'
  if (joint.lo < 0 && joint.hi > 0) return Math.abs(amount) > 0.03 ? 'Center' : 'Rotate'
  if (name === 'OvenRelease') return amount > 0.5 ? 'Release' : 'Press'
  if (name.includes('Jaw')) return amount > 0.5 ? 'Retract finger' : 'Move finger inward'
  return amount > 0.5 ? 'Close' : 'Open'
}

function Lab({ id, start, close, embedded = false }) {
  const el = useRef(),
    handle = useRef(),
    api = useRef(null),
    [obj, set] = useState(null),
    [hovered, highlight] = useState(null),
    [strength, setStrength] = useState(1),
    [mode, style] = useState('Surface'),
    [error, fail] = useState(false),
    [ready, init] = useState(false),
    labels = useRef({})
  useEffect(() => {
    const ctrl = new AbortController()
    import('./engine.js')
      .then(async (m) => {
        ctrl.signal.throwIfAborted()
        labels.current = m
        const a = await m.createViewer(
          el.current,
          id === 1 ? 'lab' : String(id),
          start,
          set,
          ctrl.signal,
          handle.current,
          highlight,
        )
        if (ctrl.signal.aborted) {
          a.dispose()
          return
        }
        api.current = a
        init(true)
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) {
          console.error(e)
          fail(true)
        }
      })
    return () => {
      ctrl.abort()
      api.current?.dispose()
    }
  }, [id, start])
  const j = obj?.joint,
    twoWay = j && j.lo < 0 && j.hi > 0,
    amount = j ? (twoWay ? j.hi : Math.abs(j.lo || j.hi)) * obj.amount : 0
  const choices =
    id === 1
      ? [
          'FridgeDoor',
          'FreezerBin_2',
          'DeskTray_3',
          'OvenDoor',
          'Near_Seat',
          'Near_Base',
          'Pillow_West',
          'SensorYaw',
          'BaseDoor_01',
          'BaseDoor_03',
          'BaseDoor_05',
          'ConsoleDoor_01',
        ]
      : id === 13
        ? ['workbench_boxLid', 'drawerCab_drawer1', 'window_leftLeaf', 'stool_seatYaw']
        : id === 12
          ? ['shoji_panelLeft', 'teaTable_teaPot', 'cabinet_slideLeft', 'teaTable_cupRight']
          : ['icebox_fridgeDoor', 'sinkRun_leftDrawer', 'sash_lowerSash', 'sinkRun_toaster']
  const viewer = (
    <div className={embedded ? 'gallery inlineLab' : 'viewer'}>
      <div className={embedded ? 'stage view' : 'view'}>
        <div className="canvas" ref={el} />
        <button
          ref={handle}
          className="dragHandle"
          style={{ visibility: ready ? 'visible' : 'hidden' }}
          aria-label="Drag selected part"
          title="Drag or use the arrow keys to move the selected part"
        >
          {j ? <MoveHorizontal size={17} /> : <Move size={17} />}
        </button>
        {!ready ? (
          <div className="loading">
            {error ? (
              <>
                <p>Unable to open the 3D view. Check WebGL support.</p>
              </>
            ) : (
              <>
                <RefreshCw />
                Loading geometry and MuJoCo…
              </>
            )}
          </div>
        ) : (
          <>
            <div className="toolTabs">
              <Tabs
                values={['Surface', 'Mesh', 'Collision']}
                value={mode}
                set={(x) => {
                  api.current.style(x)
                  style(x)
                }}
              />
            </div>
            <div className="tools">
              <button
                className="icon"
                aria-label="Room view"
                title="Room view"
                onClick={() => api.current.home()}
              >
                <View />
              </button>
              <button
                className="icon"
                title="Reset scene"
                aria-label="Reset scene"
                onClick={() => api.current.reset()}
              >
                <RotateCcw />
              </button>
            </div>
            <div className="hints">
              {obj?.force != null ? (
                <span className="forceReading">
                  <strong>{obj.force.toFixed(1)} N</strong> · Scroll to raise or lower
                </span>
              ) : hovered ? (
                <span>
                  <strong>{hovered.name}</strong> · Drag to {hovered.action}
                </span>
              ) : (
                <span>Drag to apply force · Drag empty space to orbit</span>
              )}
            </div>
          </>
        )}
      </div>
      {(embedded || (ready && obj)) && (
        <aside>
          {embedded && (
            <div className="inlineTitle">
              <button onClick={close} className="exitScene">
                <ChevronLeft size={16} />
                Back to compare
              </button>
              <h3>HomeLab</h3>
            </div>
          )}
          {ready && obj && (
            <>
              <div className="eyebrow">
                <span className="led" />
                MuJoCo · {obj.items.length} movable parts
              </div>
              <div className="pickers">
                {choices.map((k) => (
                  <button key={k} aria-pressed={obj.name === k} onClick={() => api.current.select(k)}>
                    {({BaseDoor_01: 'Pair 1', BaseDoor_03: 'Pair 2', BaseDoor_05: 'Pair 3', ConsoleDoor_01: 'Console'})[k] || labels.current.label(k)}
                  </button>
                ))}
              </div>
              <select
                value={obj.name}
                aria-label="Interactive part"
                onChange={(e) => api.current.select(e.target.value)}
              >
                <PartOptions groups={obj.groups} label={labels.current.label} />
              </select>
              <div className="between focusRow">
                <h3>{labels.current.label(obj.name)}</h3>
                <button
                  title="Focus object"
                  aria-label="Focus object"
                  className="icon"
                  onClick={() => api.current.focus()}
                >
                  <Focus />
                </button>
              </div>
              <dl>
                {[
                  [
                    'Motion',
                    j
                      ? j.slide
                        ? 'Prismatic'
                        : j.spin
                          ? 'Free rotation'
                          : 'Revolute'
                      : obj.base
                        ? 'Free assembly'
                        : 'Free body',
                  ],
                  ['USD mass', obj.kg + ' kg'],
                  ['Friction', obj.friction.toFixed(2)],
                  ['Colliders', obj.boxes],
                  ...(j
                    ? [
                        [
                          'Travel',
                          j.spin
                            ? 'Continuous'
                            : j.slide
                              ? Math.round(Math.abs(j.lo || j.hi) * 1000) + ' mm'
                              : twoWay
                                ? j.lo + '° to ' + j.hi + '°'
                                : Math.abs(j.lo || j.hi) + '°',
                        ],
                      ]
                    : [['Offset (mm)', obj.offset.join(' / ')]]),
                ].map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{v}</dd>
                  </div>
                ))}
              </dl>
              {obj.casters && (
                <div className="casters">
                  <div className="between">
                    <span>Caster direction</span>
                    <span>Wheel rpm</span>
                  </div>
                  <div className="wheelRow">
                    {obj.casters.map(({ angle, rpm, key }, i) => (
                      <button
                        key={key}
                        onClick={() => api.current.select(key)}
                        aria-pressed={key === obj.name}
                        title={'Focus caster ' + (i + 1)}
                        aria-label={'Focus caster ' + (i + 1)}
                      >
                        <ArrowRight size={16} style={{ transform: 'rotate(' + -angle + 'rad)' }} />
                        <span>{rpm}</span>
                      </button>
                    ))}
                  </div>
                </div>
              )}
              {j && (
                <>
                  <div className="between smallLabel">
                    <span>{j.spin || twoWay ? 'Rotation' : j.slide ? 'Position' : 'Opening'}</span>
                    <b>{j.slide ? Math.round(amount * 1000) + ' mm' : Math.round(amount) + '°'}</b>
                  </div>
                  <input
                    aria-label="Joint position"
                    type="range"
                    min={twoWay ? (100 * j.lo) / j.hi : 0}
                    max="100"
                    step="any"
                    value={(obj.command ?? obj.amount) * 100}
                    onChange={(e) => api.current.move(+e.target.value / 100)}
                  />
                </>
              )}
              {(j || obj.loose) && (
                <div className={obj.pair ? 'driveActions cabinetActions' : 'driveActions'}>
                  <button className="btn primary" onClick={() => api.current.toggle()}>
                    {actionLabel(obj)}
                    <ArrowRight />
                  </button>
                  {obj.pair && (
                    <button className="releaseDrive pairToggle" onClick={() => api.current.movePair(obj.pair.open ? 0 : 1)}>
                      {obj.pair.open ? 'Close pair' : 'Open pair'}
                    </button>
                  )}
                  {obj.command != null && (
                    <button
                      className="releaseDrive"
                      title="Release joint control"
                      onClick={() => api.current.disengage()}
                    >
                      Let go
                    </button>
                  )}
                </div>
              )}
              {obj.root && (
                <button className="moveBase" onClick={() => api.current.select(obj.root)}>
                  <Move size={15} /> {obj.casters ? 'Pull chair base' : 'Move entire assembly'}
                </button>
              )}
              <label className="strength">
                <span className="between">
                  <span>Grab strength</span>
                  <b>{strength.toFixed(1)}×</b>
                </span>
                <input
                  type="range"
                  aria-label="Grab strength"
                  min=".4"
                  max="2"
                  step=".1"
                  value={strength}
                  onChange={(e) => {
                    setStrength(+e.target.value)
                    api.current.strength(+e.target.value)
                  }}
                />
              </label>
              <p className="note">
                {obj.casters
                  ? 'Pull the base to roll. Drag the seat off center to spin it. Select an arrow to inspect a caster.'
                  : obj.base
                    ? 'Pull the handle to move. Grab an edge to turn the assembly.'
                    : obj.loose
                      ? 'Drag to lift and release. Hold Shift to slide horizontally.'
                      : obj.root
                        ? 'Drag a surface to pull. Shift-drag to pull the base.'
                        : 'Drag a surface or the blue handle to apply force.'}
              </p>
            </>
          )}
        </aside>
      )}
    </div>
  )
  if (embedded) return viewer
  return (
    <Overlay title="HomeLab  /  Interactive Scene" close={close} full>
      {viewer}
    </Overlay>
  )
}
function App() {
  const [lab, show] = useState(() =>
    new URLSearchParams(location.search).get('explore') === 'chair' ? { id: 1, start: 'Near_Base' } : null,
  )
  const open = (id, start) => show({ id, start })
  const closeLab = () => {
    show(null)
    const url = new URL(location.href)
    if (url.searchParams.get('explore') === 'chair') {
      url.searchParams.delete('explore')
      history.replaceState(null, '', url)
    }
  }
  useEffect(() => {
    // The section may not exist when the browser first resolves a direct link.
    if (location.hash && window.scrollY === 0) {
      document.getElementById(location.hash.slice(1))?.scrollIntoView({ behavior: 'instant' })
    }
  }, [])
  return (
    <>
      <Header />
      <main>
        <Story open={open} />
        <Overview Overlay={Overlay} />
        <Worlds />
        <Inspector />
        <Methods Overlay={Overlay} />
        <Results />
        <Applications Heading={Heading} />
      </main>
      <footer className="wrap">
        <span>
          Forma-WorldAgent <i /> <small>Forma AI Research · 2026</small>
        </span>
        <div className="footerLinks">
          <a href="./THIRD_PARTY_NOTICES.txt" target="_blank" rel="noreferrer">
            Third-party notices
          </a>
          <a href="#home">
            Back to top <ArrowUp size={15} />
          </a>
        </div>
      </footer>
      {lab && <Lab {...lab} close={closeLab} />}
    </>
  )
}
createRoot(document.getElementById('root')).render(<App />)
