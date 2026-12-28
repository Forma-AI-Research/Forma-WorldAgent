import React, { useEffect, useMemo, useState, useRef } from 'react'
import {
  ArrowLeft,
  Camera,
  Scan,
  Layers,
  Expand,
  Minimize,
  RotateCcw,
  Play,
  Pause,
  Move3D,
  ChevronDown,
} from 'lucide-react'
const names = {
  Throw: 'Bed runner',
  Folded_sheet: 'Folded sheet',
  Merino: 'Wool blanket',
  Knit_throw: 'Knit throw',
  Velour_quilt: 'Velour duvet',
  Quilt: 'Duvet',
  Coverlet: 'Bed throw',
  Turn_down: 'Folded top sheet',
  Press: 'Press & recovery · FEM',
  Lift: 'Lift and release blanket · FEM',
  Quilt_lift: 'Lift and release duvet · FEM',
  Steamer: 'Move steamer onto washer',
  Wool_throw: 'Lift & replace wool blanket',
  Blue_cushion: 'Remove & replace blue cushion',
  Back_cushion: 'Lift & replace back cushion',
  Seat_cushion: 'Remove & replace seat cushion',
  Refrigerator_shelf: 'Open fridge & remove shelf',
  Ivory_sofa: 'Sofa frame',
  Ivory_sofa_back_00: 'Back cushion · left',
  Ivory_sofa_back_01: 'Back cushion · right',
  Ivory_sofa_seat_00: 'Seat cushion · left',
  Ivory_sofa_seat_01: 'Seat cushion · right',
  Cold_door_1: 'Freezer door',
  Break: 'Break shot',
  Workcell: 'Grasp, lift & transfer',
  Jib: 'Hydraulic jib',
  Dust_cover: 'Turntable cover',
  Cold_door_2: 'Refrigerator door',
  Desk_drawer__1: 'Left desk drawer',
  Desk_drawer_1: 'Right desk drawer',
  Host: 'Head chair',
  Window: 'Window-side dining chair',
  West_front: 'Front left chair',
  West_back: 'Rear left chair',
  East_front: 'Front right chair',
  East_back: 'Rear right chair',
  Hallway: 'Hallway door',
  Hall_handle: 'Hallway door handle',
  Organ_pipe: 'Columnar cactus',
  Folded_deer: 'Deer figurine',
  Fig: 'Potted fig tree',
  High_nest: 'Tall nesting table',
  Low_nest: 'Low nesting table',
  Round_end: 'Round side table',
  Buffet_drawer0: 'Lower sideboard drawer',
  Buffet_drawer1: 'Upper sideboard drawer',
  Cutlery_1: 'Lower cutlery drawer',
  Cutlery_2: 'Upper cutlery drawer',
  Saucepans_1: 'Lower pan drawer',
  Saucepans_2: 'Upper pan drawer',
  Dryer_portal: 'Dryer door',
  Ash_pan: 'Ash drawer',
  Sham: 'Bed pillow',
  Hardback: 'Coffee table book',
  Espresso: 'Espresso cup',
  Makeup_drawer_1: 'Left vanity drawer',
  Makeup_drawer1: 'Right vanity drawer',
  Washer_portal: 'Washer door',
  Lid: 'Storage lid',
}
const accessLabel = {
  Washer_portal: 'Open washer door',
  Dryer_portal: 'Open dryer door',
  Dust_cover: 'Lift turntable cover',
  Cold_door_1: 'Open freezer door',
  Cold_door_2: 'Open fridge door',
  Oven_glass: 'Open oven door',
}
const clothLabels = {
  area_rug:'Rug', roman_shade:'Roman blind', curtain:'Curtain',
  back_cushion:'Back cushion', pillow:'Pillow', seat_pad:'Seat cushion',
  head_pad:'Padded headboard', arm_pad:'Arm pad', deck_foam:'Seat foundation', mattress:'Mattress',
  turned_sheet:'Folded sheet', sheet:'Sheet', knit_throw:'Knit throw',
  wool_throw:'Wool blanket', duvet:'Duvet', coverlet:'Coverlet',
  throw:'Throw blanket', bedspread:'Bed runner',
}
function readable(k) {
  if (!k) return ''
  if (names[k]) return names[k]
  if (k.startsWith('Push_')) return 'Push · ' + readable(k.slice(5))
  const title = k
    .replaceAll('__', ' L ')
    .replaceAll('_', ' ')
    .replace(/([a-z])([0-9])/g, '$1 $2')
    .replace(/\bL\b/g, 'left')
    .replace(/\bR\b/g, 'right')
    .replace(/\s+/g, ' ')
  return title[0].toUpperCase() + title.slice(1)
}
function display(q, b) {
  return b.joint.slide ? (q * 1000).toFixed(0) + ' mm' : (q / b.unit).toFixed(1) + '°'
}
const empty = { time: 0, duration: 0, playing: false, q: 0, command: 0, holding: false }

function Parts({ api, selected, displayName }) {
  const choices = useMemo(() => {
    const fabrics = []
    const out = [[], []]
    for (const b of api.parts)
      (b.fabric ? fabrics : out[b.joint ? 0 : 1]).push(
        <option key={b.name} value={b.name}>
          {displayName(b.name)}
        </option>,
      )
    const groups = out.map((items, i) => (
      <optgroup
        key={i}
        label={(i ? 'Free objects' : 'Joints') + ' · ' + items.length}
      >
        {items}
      </optgroup>
    ))
    if (fabrics.length) groups.unshift(
      <optgroup key="fabrics" label={'Flexible fabrics' + ' · ' + fabrics.length}>
        {fabrics}
      </optgroup>,
    )
    return groups
  }, [api, displayName])
  return (
    <div className="d15-select">
      <select
        aria-label="Interactive part"
        value={selected.kg ? selected.name : selected.focusKey}
        onChange={(e) => {
          const name = e.target.value
          api.choose(name, api.parts.some((b) => b.name === name && b.fabric))
        }}
      >
        {!selected.kg && (
          <option value={selected.focusKey}>{clothLabels[selected.role] || displayName(selected.focusKey)}</option>
        )}
        {choices}
      </select>
      <ChevronDown size={16} />
    </div>
  )
}

export default function Viewer({ room, poster, close, displayName = readable, hidePressureTest = false }) {
  const host = useRef(null),
    stage = useRef(null)
  const [attempt, reload] = useState(0)
  const [full, fullscreen] = useState(false)
  const [api, loaded] = useState(null)
  const [progress, report] = useState(0)
  const [error, fail] = useState('')
  const [part, select] = useState(null),
    [hover, onHover] = useState(null)
  const [mode, change] = useState('live'),
    [clip, pick] = useState(room.first)
  const [sample, measure] = useState(empty)
  const [rate, speed] = useState(1)
  useEffect(() => {
    const ctl = new AbortController()
    const { signal } = ctl
    let id = 0
    fail('')
    loaded(null)
    report(0)
    change('live')
    measure(empty)
    select(null)
    pick(room.first)
    speed(1)
    onHover(null)
    function onMode(m, k) {
      change(m)
      if (k) pick(k)
      const url = new URL(location.href)
      if (m === 'replay' && k) url.searchParams.set('replay', k)
      else url.searchParams.delete('replay')
      history.replaceState(history.state, '', url)
    }
    function onLost() {
      fail('Your browser paused the 3D view. Reload to resume.')
      ctl.abort()
    }
    async function start() {
      try {
        const { openRoom } = await import('./scene.js')
        if (signal.aborted) return
        const url = './demo15/' + room.id + '/room.d15?v=' + room.version
        const result = await openRoom(host.current, url, room, signal, {
          progress: report,
          onPart: select,
          onMode,
          onHover,
          onSample: measure,
          onLost,
        })
        if (!signal.aborted) {
          // The original recording also supplies deformation data for the fabric clips.
          // Only filter the replay choices, leaving the decoded scene intact.
          const actions = hidePressureTest ? result.actions.filter((k) => k !== 'Press') : result.actions
          loaded({ ...result, actions })
          const q = new URLSearchParams(location.search)
          const replay = q.get('replay')
          if (replay && q.get('scene') === room.id) {
            const name = replay === 'first' ? room.first : replay
            if (actions.includes(name)) result.action(name)
            else onMode('live')
          } else if (q.get('part') && q.get('scene') === room.id && (result.parts.some(b=>b.fabric && b.name===q.get('part')))) {
            result.inspect(q.get('part'))
          }
        }
      } catch (e) {
        if (!signal.aborted) {
          console.warn(e)
          fail(
            'Could not load the interactive scene. Check WebGL 2 and your connection, then try again.',
          )
          ctl.abort()
        }
      }
    }
    id = requestAnimationFrame(start)
    return () => {
      cancelAnimationFrame(id)
      ctl.abort()
    }
  }, [room, attempt, hidePressureTest])
  useEffect(() => {
    const f = () => fullscreen(document.fullscreenElement === stage.current)
    document.addEventListener('fullscreenchange', f)
    return () => document.removeEventListener('fullscreenchange', f)
  }, [])
  function zoom() {
    const action = full ? document.exitFullscreen() : stage.current.requestFullscreen()
    action?.catch(() => {})
  }
  const ready = api && part && !error
  const live = mode === 'live'
  const j = part?.joint
  const cloth = part?.fabric
  const held = !!cloth && sample.lift === cloth
  const liftHeight = held ? (sample.height > 0 ? '+' : '') + sample.height + ' cm' : ''
  const clothAction = held ? 'Release' : 'Lift fabric'
  const fixedSurface = part && !part.kg && part.focusKey
  const selection = part?.focusKey && clothLabels[part.role]
  const returning = j && Math.abs(sample.q) > 0.31 * Math.abs(part.open)
  const jointAction = returning
    ? 'Return'
    : j?.spin
      ? 'Rotate'
      : part?.name === 'Jib'
        ? 'Raise arm'
        : j?.slide
          ? 'Slide'
          : 'Turn'
  const goLive = () => {
    const keepDetail = !live && ['Press','Lift','Quilt_lift'].includes(clip)
    api.live()
    if (!keepDetail) api.home()
  }
  const format = (t) => t.toFixed(2) + ' s'
  return (
    <div className="gallery d15-lab">
      <div
        ref={stage}
        className="stage"
        style={{ aspectRatio: room.w / room.h }}
        aria-busy={!ready && !error}
      >
        <div ref={host} className="d15-surface" />
        {!ready ? (
          <div
            className="d15-fallback"
            style={{ backgroundImage: 'linear-gradient(#0b193683,#0b193683),url(' + poster + ')' }}
          >
            {error ? (
              <>
                <span>{error}</span>
                <button className="btn" onClick={() => reload((n) => n + 1)}>
                  <RotateCcw size={15} /> Try again
                </button>
              </>
            ) : (
              <>
                <span aria-live="polite">
                  Loading {room.title.toLowerCase()} · {Math.floor(progress * 100)}%
                </span>
                <progress value={progress} max="1" />
              </>
            )}
          </div>
        ) : (
          <>
            <div className="d15-toolbox">
              <button
                className="icon"
                title={'Match input camera (1)'}
                aria-label="Input camera"
                onClick={() => api.home()}
              >
                <Camera />
              </button>
              <button
                className="icon"
                title={'View from above (2)'}
                aria-label="View from above"
                onClick={() => api.home('plan')}
              >
                <Layers />
              </button>
              {live && (
                <button
                  className="icon"
                  title={'Focus selection (F)'}
                  aria-label="Focus selection"
                  onClick={() => api.frame()}
                >
                  <Scan />
                </button>
              )}
              {document.fullscreenEnabled && (
                <button
                  className="icon"
                  title={'Full screen'}
                  aria-label={full ? 'Exit full screen' : 'Full screen'}
                  onClick={zoom}
                >
                  {full ? <Minimize /> : <Expand />}
                </button>
              )}
            </div>
            <div className="d15-hud" data-part={live ? part.focusKey || part.name : undefined}>
              {live && held ? displayName(cloth) + '  ·  ' + liftHeight : live
                ? hover
                  ? (clothLabels[hover.role] || displayName(hover.name))
                  : selection || displayName(part.name)
                : 'Isaac Sim · ' + displayName(clip)}
            </div>
            {full && (
              <div className="d15-controls">
                <button className="btn" style={live && fixedSurface ? {display:'none'} : undefined} onClick={() => api.toggle()}>
                  {live
                    ? j
                      ? jointAction
                      : cloth ? clothAction : 'Push'
                    : sample.playing
                      ? 'Pause'
                      : 'Play'}
                </button>
                <button className="btn" onClick={() => api.reset()}>
                  Reset
                </button>
              </div>
            )}
          </>
        )}
      </div>
      <div className="details">
        <button className="exitScene d15-back" onClick={close}>
          <ArrowLeft size={16} /> Back to compare
        </button>
        <h3>{room.title}</h3>
        <div className="tabs d15-modes">
          <button aria-pressed={live} disabled={!ready} onClick={goLive}>
            Live physics
          </button>
          <button aria-pressed={!live} disabled={!ready} onClick={() => api.action(clip)}>
            Isaac Sim replay
          </button>
        </div>
        {ready ? (
          live ? (
            <>
              <div className="d15-caption">
                <span>
                  {j
                    ? j.slide
                      ? 'Prismatic joint'
                      : 'Revolute joint'
                    : cloth ? 'Flexible fabric'
                    : fixedSurface ? 'Attached fabric'
                      : part.focusKey && part.focusKey !== part.name ? 'Furniture frame'
                      : 'Free object'}
                </span>
                <output>
                  {j
                    ? display(sample.q, part)
                    : held ? liftHeight
                    : fixedSurface
                      ? 'Drag surface'
                      : part.kg < 1
                        ? Math.round(part.kg * 1000) + ' g'
                        : +part.kg.toFixed(2) + ' kg'}
                </output>
              </div>
              <Parts api={api} selected={part} displayName={displayName} />
              {j && (
                <input
                  className="d15-slider"
                  type="range"
                  min={part.lo}
                  max={part.hi}
                  value={sample.command}
                  aria-label="Joint target"
                  aria-valuetext={display(sample.command, part)}
                  step={(part.hi - part.lo) / 1000}
                  onChange={(e) => api.target(+e.target.value)}
                />
              )}
              <div className="d15-controls">
                <button className="btn primary" style={fixedSurface ? {display:'none'} : undefined} data-d15="toggle" onClick={() => api.toggle()}>
                  <Move3D />
                  {j
                    ? jointAction
                    : part.name === 'Cue_ball'
                      ? 'Break shot'
                      : cloth ? clothAction : 'Push'}
                </button>
                {j && (
                  <button className="btn" disabled={!sample.holding} onClick={() => api.release()}>
                    Release
                  </button>
                )}
                <button className="btn" data-d15="reset" onClick={() => api.reset()}>
                  <RotateCcw />
                  Reset
                </button>
              </div>
              {sample.cover ? (
                <div className="d15-controls">
                  <button className="btn" data-d15="access" onClick={() => api.openCover()}>
                    {accessLabel[sample.cover]}
                  </button>
                </div>
              ) : (
                <p>
                  {cloth ? 'Drag any point to lift and fold the fabric. Release to let it fall. Shift-drag to slide it across the surface.' : room.flex ? 'Press or pull fabric. Shift-drag to move its frame or rail. Drag empty space to orbit, scroll to zoom.' : 'Drag an object to move it. Drag empty space to orbit, or scroll to zoom. Double-click a part to focus.'}
                </p>
              )}
              <small className="sceneStatus">{cloth ? 'XPBD cloth · MuJoCo rigid bodies' : room.flex ? 'MuJoCo · Live · approximate elasticity' : 'MuJoCo · Live in your browser'}</small>
            </>
          ) : (
            <>
              <div className="d15-caption">
                <span>Recorded motion</span>
                <output>
                  {format(sample.time)} / {format(sample.duration)}
                </output>
              </div>
              <div className="d15-select">
                <select value={clip} aria-label="Isaac Sim clip" onChange={(e) => api.action(e.target.value)}>
                  {api.actions.map((k) => (
                    <option value={k} key={k}>
                      {displayName(k)}
                    </option>
                  ))}
                </select>
                <ChevronDown size={16} />
              </div>
              <input
                type="range"
                className="d15-slider"
                aria-label="Replay time"
                min="0"
                max={sample.duration}
                step="0.001"
                value={sample.time}
                onChange={(e) => api.seek(+e.target.value)}
              />
              <div className="d15-controls">
                <button className="btn primary" data-d15="play" onClick={() => api.toggle()}>
                  {sample.playing ? (
                    <>
                      <Pause />
                      Pause
                    </>
                  ) : (
                    <>
                      <Play />
                      Play
                    </>
                  )}
                </button>
                <div className="tabs">
                  {[0.25, 0.5, 1].map((v) => (
                    <button
                      key={v}
                      aria-pressed={rate === v}
                      onClick={() => {
                        api.speed(v)
                        speed(v)
                      }}
                    >
                      {v}×
                    </button>
                  ))}
                </div>
              </div>
              <p>
                Scrub the recording or orbit around the moving parts. Return to live physics to move them yourself.
              </p>
              <small className="sceneStatus">
                Isaac Sim 6.0 · {['Press','Lift','Quilt_lift'].includes(clip) ? 'FEM · 24 fps' : 'PhysX · 30 fps recording'}
              </small>
            </>
          )
        ) : (
          <p>{room.copy}</p>
        )}
      </div>
    </div>
  )
}
