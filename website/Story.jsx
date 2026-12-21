import React, { useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  Box,
  Camera,
  ChevronDown,
  ChevronsLeftRight,
  Mouse,
  Plus,
  RotateCcw,
  Scan,
  Play,
  Maximize2,
} from 'lucide-react'
import { siGithub, siArxiv, siHuggingface } from 'simple-icons'
import { Assembly, ActionFrames, useAction, ramp, smooth } from './HomeLabStory'
import './story.css'

const publications = [
  { label: 'Code', icon: siGithub, href: 'https://github.com/Forma-AI-Research/Forma-WorldAgent' },
  { label: 'arXiv', icon: siArxiv },
  { label: 'Benchmark', icon: siHuggingface },
]
const steps = [
  [0, 'Real Capture'],
  [0.235, 'Room Shell'],
  [0.337, 'Cabinetry'],
  [0.398, 'Appliances'],
  [0.5, 'Workspace'],
  [0.612, 'Bedding'],
  [0.692, 'Furniture'],
  [0.78, 'Robot'],
  [0.91, 'Compare'],
]
// Percentages are in the uncropped 4:3 reference camera image.
const targets = [
  ['OvenDoor', 10.4, 47.4, 'Open microwave'],
  ['Near_Seat', 32.4, 56.4, 'Spin chair'],
  ['FridgeDoor', 44, 40, 'Open fridge'],
  ['DeskTray_3', 59.9, 44.2, 'Pull drawer'],
  ['Pillow_West', 74, 50.2, 'Lift pillow'],
  ['SensorYaw', 84.8, 44.6, 'Turn robot head'],
]
function PublicationTitle({ fade }) {
  return (
    <div
      className="paperTitle"
      inert={fade === 1}
      style={{ opacity: 1 - fade, transform: 'translateY(' + -36 * fade + 'px)' }}
    >
      <h1>
        Forma-WorldAgent
        <span>
          Efficient Agentic World Generation
          <br />
          Via Physical Constraints And Scene Dependencies
        </span>
      </h1>
      <div className="byline">Forma AI Research</div>
      <div className="paperLinks">
        {publications.map(({ icon, label, href }) => {
          const Tag = href ? 'a' : 'button'
          return (
            <Tag key={label} {...(href ? { href } : { type: 'button', disabled: true })}>
              <svg viewBox="0 0 24 24" aria-hidden="true">
                <path fill="currentColor" d={icon.path} />
              </svg>
              <span>
                {label}
                {!href && <small className="releaseNote"> (Coming soon)</small>}
              </span>
            </Tag>
          )
        })}
      </div>
    </div>
  )
}

function Stops({ p, index, move }) {
  return (
    <div className="stops" role="group" aria-label="Construction stages">
      {steps.map(([pos, name], i) => (
        <button
          key={name}
          aria-label={name}
          aria-pressed={index === i}
          style={{ '--fill': i === 0 ? 1 : ramp(p, steps[i - 1][0], pos) }}
          onClick={() => move(pos)}
        >
          <span>{name}</span>
        </button>
      ))}
    </div>
  )
}

function useStory(area) {
  const [p, set] = useState(0)
  const auto = useRef(0)
  const stop = () => {
    cancelAnimationFrame(auto.current)
    auto.current = 0
  }
  useEffect(() => {
    const root = area.current
    let frame = 0,
      last = -1,
      time = 0,
      lastInput = 0,
      settled = false
    const reduced = matchMedia('(prefers-reduced-motion: reduce)')
    const update = (now) => {
      frame = 0
      const distance = root.offsetHeight - root.firstElementChild.offsetHeight
      const rect = root.getBoundingClientRect()
      const raw = ramp(-rect.top, 0, distance)
      // Finish bringing in the controls when scrolling stops halfway through
      // the comparison reveal. Never adjust the page's physical scroll position.
      if (raw < 0.82) settled = false
      if (raw >= 0.888 || (raw >= 0.833 && now - lastInput > 280)) settled = true
      const pos = settled ? Math.max(0.893, raw) : raw
      // Time-based smoothing keeps wheel notches fluid even on high-refresh displays.
      // Use native scrolling, including trackpad momentum and reverse scrolling.
      const dt = Math.min(32, now - time)
      time = now
      if (last < 0 || reduced.matches || Math.abs(last - pos) < 0.00015 || rect.bottom <= 0) last = pos
      else last += (pos - last) * (1 - Math.exp(-dt / 78))
      set(reduced.matches ? (last < 0.4 ? 0 : 1) : last)
      if (last !== pos || (raw >= 0.833 && !settled)) frame = requestAnimationFrame(update)
    }
    const read = () => {
      lastInput = performance.now()
      if (!frame) frame = requestAnimationFrame(update)
    }
    const breaks = ['wheel', 'touchstart', 'keydown', 'pointerdown']
    for (const name of breaks) window.addEventListener(name, stop, { passive: true })
    window.addEventListener('scroll', read, { passive: true })
    window.addEventListener('resize', read)
    reduced.addEventListener('change', read)
    update(performance.now())
    return () => {
      stop()
      cancelAnimationFrame(frame)
      for (const name of breaks) window.removeEventListener(name, stop)
      window.removeEventListener('scroll', read)
      window.removeEventListener('resize', read)
      reduced.removeEventListener('change', read)
    }
  }, [])
  function move(to, play = false) {
    stop()
    const root = area.current
    const distance = root.offsetHeight - root.firstElementChild.offsetHeight
    const y = root.getBoundingClientRect().top + window.scrollY + distance * to
    const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches
    if (!play || reduced) {
      window.scrollTo({ top: y, behavior: reduced ? 'instant' : 'smooth' })
      return
    }
    const start = performance.now(),
      from = window.scrollY
    const tick = (now) => {
      const k = ramp(now - start, 0, 9600)
      window.scrollTo({ top: from + (y - from) * k, behavior: 'instant' })
      auto.current = k < 1 ? requestAnimationFrame(tick) : 0
    }
    auto.current = requestAnimationFrame(tick)
  }
  return [p, move]
}

function Pins({ open, p, finished, action }) {
  return (
    <div className="cameraFrame pins" inert={!finished}>
      {targets.map(([id, x, y, label], i) => {
        const amount = smooth(p - i * 0.006, 0.821, 0.858)
        return (
          <button
            key={id}
            aria-label={label}
            className={'objectPin' + (action.id === id && action.pose ? ' previewing' : '')}
            style={{ left: x + '%', top: y + '%', opacity: amount, '--scale': 0.45 + 0.55 * amount }}
            onPointerEnter={(e) => {
              if (e.pointerType === 'mouse' && !e.buttons) action.preview(id, e.currentTarget)
            }}
            onPointerLeave={() => action.preview(null)}
            onFocus={(e) => {
              if (e.currentTarget.matches(':focus-visible')) action.preview(id, e.currentTarget)
            }}
            onBlur={() => action.preview(null)}
            onClick={() => {
              action.preview(null)
              open(1, id)
            }}
          >
            <Plus size={16} strokeWidth={2.5} />
            <span>
              {label} <ArrowUpRight size={13} />
            </span>
          </button>
        )
      })}
    </div>
  )
}

export function Story({ open }) {
  const area = useRef(null)
  const [p, move] = useStory(area)
  const [split, setSplit] = useState(50)
  const fade = smooth(p, 0, 0.092)
  const wipe = smooth(p, 0.084, steps[1][0])
  const reveal = smooth(p, 0.785, 0.888)
  const finished = reveal === 1
  const action = useAction(finished, split)
  const index = steps.findLastIndex(([pos]) => p >= pos - 0.043)
  const intro = p < 0.091
  const edge = wipe < 1 ? 100 * wipe : action.edge * reveal
  const exit = smooth(p, 0.78, 0.832)
  const enter = smooth(p, 0.826, 0.888)
  const compare = () => move(steps.at(-1)[0])
  const StatusIcon = index === 0 ? Camera : index === 1 ? Scan : Box
  return (
    <section id="home" className="story" ref={area} aria-label="From a photograph to an interactive scene">
      <div className="storyScreen" style={{ '--fit': smooth(p, 0.018, 0.194), '--split': edge + '%' }}>
        <div className="cinema">
          <div className="cameraFrame">
            <Assembly p={Math.min(p, 0.78)} />
            {p >= 0.55 && <ActionFrames id={action.id} pose={action.pose} />}
          </div>
          <div
            className="capture"
            style={{
              clipPath: wipe < 1 ? 'inset(0 0 0 var(--split))' : 'inset(0 calc(100% - var(--split)) 0 0)',
            }}
          >
            <div className="cameraFrame">
              <img src="./homelab/input.webp" alt="Original photograph of HomeLab" fetchPriority="high" />
            </div>
          </div>
          {wipe > 0 && wipe < 1 && (
            <div
              className="scanBeam"
              aria-hidden="true"
              style={{ opacity: smooth(wipe, 0, 0.045) * (1 - smooth(wipe, 0.946, 1)) }}
            />
          )}
          {reveal > 0 && (
            <div className="splitBar" style={{ opacity: reveal }}>
              <span>
                <ChevronsLeftRight size={23} />
              </span>
            </div>
          )}
          {finished && (
            <input
              className="splitInput"
              type="range"
              aria-label="Compare real capture and simulation"
              min="0"
              max="100"
              value={split}
              onChange={(e) => setSplit(Number(e.target.value))}
            />
          )}
          {p > 0.82 && <Pins open={open} p={p} finished={finished} action={action} />}
        </div>
        <div className="shade" aria-hidden="true" style={{ opacity: 1 - fade }} />
        <div className="vignette" aria-hidden="true" />
        <PublicationTitle fade={fade} />
        {enter > 0 && (
          <div
            className="shotLabels wrap"
            style={{ opacity: enter, transform: 'translateY(' + -10 * (1 - enter) + 'px)' }}
          >
            <span style={{ opacity: smooth(edge, 9, 19) }}>
              <Camera />
              Real Capture
            </span>
            <span style={{ opacity: 1 - smooth(edge, 81, 91) }}>
              <Box />
              Simulation
            </span>
          </div>
        )}
        {enter > 0 && (
          <div
            className="storyControls wrap"
            inert={!finished}
            style={{ opacity: enter, transform: 'translateY(' + 12 * (1 - enter) + 'px)' }}
          >
            <button className="restart" onClick={() => move(0)}>
              <RotateCcw />
              Replay
            </button>
            <span className="instruction">
              Drag to compare <i />{' '}
              <span className="hoverPrompt">
                Hover to preview <i />
              </span>{' '}
              Select an object
            </span>
            <button className="goLab" onClick={() => open(1)}>
              <Box />
              Explore in 3D
              <ArrowUpRight />
            </button>
          </div>
        )}
        {exit < 1 && (
          <div
            className="storyControls wrap"
            style={{ opacity: 1 - exit, transform: 'translateY(' + 10 * exit + 'px)' }}
          >
            <span className="phase">
              <StatusIcon />
              {steps[index][1]}
            </span>
            {intro ? (
              <button className="scrollCue" onClick={() => move(steps.at(-1)[0], true)}>
                <Mouse size={19} /> Scroll to build <ChevronDown size={18} />
              </button>
            ) : (
              <Stops p={p} index={index} move={move} />
            )}
            <button className="jump" onClick={compare}>
              Skip to compare <ArrowRight />
            </button>
          </div>
        )}
      </div>
    </section>
  )
}

// Chapter positions follow the embedded RoomTour60 timeline.
const chapters = [
  [0, 'Living Room'],
  [4, 'Sofa Throw'],
  [9.8, 'Media Cabinet'],
  [19.5, 'Can Toss'],
  [28.8, 'Bedroom Door'],
  [33.1, 'Duvet'],
  [35, 'Green Throw'],
  [44.4, 'Wardrobe'],
  [49.9, 'Dresser'],
]
const tour = './tour/RoomTour60.mp4?v=2'
const input = './tour/Home.webp'
export function Overview({ Overlay }) {
  const video = useRef(null)
  const [active, select] = useState(-1)
  const [started, start] = useState(false)
  const [zoom, expand] = useState(false)
  const [problem, status] = useState(false)
  function playFrom(t) {
    const el = video.current
    const rect = el.getBoundingClientRect()
    if (rect.top < document.querySelector('header').offsetHeight || rect.bottom > innerHeight)
      el.scrollIntoView({ block: 'center', behavior: 'instant' })
    el.currentTime = t
    start(true)
    el.play().catch((e) => {
      if (e.name !== 'AbortError') status(true)
    })
  }
  useEffect(() => {
    const el = video.current
    const monitor = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting && !document.fullscreenElement && document.pictureInPictureElement !== el)
        el.pause()
    })
    monitor.observe(el)
    return () => monitor.disconnect()
  }, [])
  return (
    <section id="overview">
      <div className="wrap content">
        <div className="filmHeader">
          <h2>Overview</h2>
          <p>
            From a single image to two connected rooms. Follow the camera as windows slide, drawers open and a
            tossed can rolls inside a moving bin.
          </p>
        </div>
        <div className="tourLayout">
          <div className="reel">
            <video
              ref={video}
              controls={started}
              controlsList="nodownload"
              muted
              playsInline
              preload="metadata"
              poster="./tour/HD0000.jpg"
              aria-label="One-minute room tour"
              onPlay={() => {
                start(true)
                status(false)
              }}
              onEnded={() => {
                start(false)
                select(-1)
              }}
              onError={() => status(true)}
              onTimeUpdate={(e) => {
                if (!e.target.ended) select(chapters.findLastIndex(([t]) => t <= e.target.currentTime))
              }}
            >
              <source src={tour} type='video/mp4; codecs="avc1.640028"' />
              <source src="./tour/RoomTour60.webm?v=2" type="video/webm" onError={() => status(true)} />
            </video>
            {!started && !problem && (
              <button className="filmCover" aria-label="Play overview video" onClick={() => playFrom(0)}>
                <span>
                  <Play size={28} fill="currentColor" />
                </span>
                <strong>
                  Simulation <i /> Room Tour
                </strong>
                <time dateTime="PT1M">1:00</time>
              </button>
            )}
            {problem && (
              <button
                className="tourRetry"
                onClick={() => {
                  status(false)
                  video.current.load()
                  playFrom(0)
                }}
              >
                Retry playback
              </button>
            )}
          </div>
          <div className="tourGuide">
            <button
              type="button"
              className="tourInput"
              aria-label="Expand input image"
              onClick={() => {
                video.current.pause()
                expand(true)
              }}
            >
              <img src={input} loading="lazy" alt="Input image of the living room and bedroom" />
              <span>Input Image</span>
              <Maximize2 size={16} />
            </button>
            <div className="chapters" aria-label="Video chapters">
              {chapters.map(([t, name], i) => (
                <button key={t} aria-pressed={i === active} onClick={() => playFrom(t)}>
                  <small>0:{String(Math.floor(t)).padStart(2, '0')}</small>
                  {name}
                  <Play size={11} fill="currentColor" />
                </button>
              ))}
            </div>
          </div>
        </div>
        <figure className="workflowFigure">
          <a
            className="overviewWorkflow"
            href="./tour/forma-worldagent.png"
            target="_blank"
            rel="noopener"
            aria-label="Open the full-resolution Forma-WorldAgent workflow in a new tab"
            onClick={() => video.current.pause()}
          >
            <img
              src="./tour/forma-worldagent-preview.png"
              srcSet="./tour/forma-worldagent-preview.png 1650w, ./tour/forma-worldagent.png 4400w"
              sizes="(max-width: 1386px) 88vw, 1220px"
              width="4400"
              height="2552"
              loading="lazy"
              decoding="async"
              alt="Resizing the desk triggers a clearance check. A red hatched area marks where the drawer would hit the chair. Moving the chair left lets the drawer open fully without changing the bookshelf."
            />
            <Maximize2 size={18} aria-hidden="true" />
          </a>
          <figcaption>
            <p>
              From a single image, four agents plan the layout, model objects in parallel, assemble the 3D scene,
              and check its appearance and physics. <strong>Constraint-Guided Adaptive Repair</strong> matches
              each violation to a local adjustment, a bounded parameter edit, or a module rebuild.{' '}
              <strong>Dependency-Guided Incremental Reconstruction</strong> uses the scene graph to update only
              affected objects. When the resized desk’s drawer hits the chair, the system shifts the chair
              and leaves the bookshelf in place.
            </p>
          </figcaption>
        </figure>
        {zoom && (
          <Overlay close={() => expand(false)} title="Input Image">
            <img className="tourOriginal" src={input} alt="Living room and bedroom, original input" />
          </Overlay>
        )}
      </div>
    </section>
  )
}
