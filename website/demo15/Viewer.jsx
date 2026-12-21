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
  Washer_portal: ['Open washer door', '打开洗衣机门'],
  Dryer_portal: ['Open dryer door', '打开烘干机门'],
  Dust_cover: ['Lift turntable cover', '掀开唱机防尘罩'],
  Cold_door_1: ['Open freezer door', '打开冷冻室门'],
  Cold_door_2: ['Open fridge door', '打开冷藏室门'],
  Oven_glass: ['Open oven door', '打开烤箱门'],
}
const clothLabels = {
  area_rug:['Rug','地毯'], roman_shade:['Roman blind','罗马帘'], curtain:['Curtain','窗帘'],
  back_cushion:['Back cushion','靠背软垫'], pillow:['Pillow','枕头'], seat_pad:['Seat cushion','座垫'],
  head_pad:['Padded headboard','床头软包'], arm_pad:['Arm pad','扶手软垫'], deck_foam:['Seat foundation','沙发底垫'], mattress:['Mattress','床垫'],
  turned_sheet:['Folded sheet','翻折床单'], sheet:['Sheet','床单'], knit_throw:['Knit throw','针织毯'],
  wool_throw:['Wool blanket','羊毛毯'], duvet:['Duvet','被子'], coverlet:['Coverlet','床罩'],
  throw:['Throw blanket','盖毯'], bedspread:['Bed runner','床尾毯'],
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

function Parts({ api, selected, displayName, cn }) {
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
        label={(cn ? (i ? '自由物体' : '可动关节') : i ? 'Free objects' : 'Joints') + ' · ' + items.length}
      >
        {items}
      </optgroup>
    ))
    if (fabrics.length) groups.unshift(
      <optgroup key="fabrics" label={(cn ? '柔性织物' : 'Flexible fabrics') + ' · ' + fabrics.length}>
        {fabrics}
      </optgroup>,
    )
    return groups
  }, [api, displayName, cn])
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
          <option value={selected.focusKey}>{clothLabels[selected.role]?.[cn ? 1 : 0] || displayName(selected.focusKey)}</option>
        )}
        {choices}
      </select>
      <ChevronDown size={16} />
    </div>
  )
}

export default function Viewer({ room, poster, close, cn = false, displayName = readable, hidePressureTest = false }) {
  const text = (en, zh) => (cn ? zh : en)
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
      fail(text('Your browser paused the 3D view. Reload to resume.', '浏览器暂停了三维视图，请重新加载。'))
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
          } else if (q.get('part') && q.get('scene') === room.id && (cn || result.parts.some(b=>b.fabric && b.name===q.get('part')))) {
            result.inspect(q.get('part'))
          }
        }
      } catch (e) {
        if (!signal.aborted) {
          console.warn(e)
          fail(
            text(
              'Could not load the interactive scene. Check WebGL 2 and your connection, then try again.',
              '交互场景加载失败，请确认浏览器支持 WebGL 2，并检查本地服务。',
            ),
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
  }, [room, attempt, hidePressureTest, cn])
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
  const clothAction = held ? text('Release','松开') : text('Lift fabric','提起织物')
  const fixedSurface = part && !part.kg && part.focusKey
  const selection = part?.focusKey && clothLabels[part.role]?.[cn ? 1 : 0]
  const layered = part?.focusKey && (part.role === 'deck_foam' || part.role === 'mattress')
  const returning = j && Math.abs(sample.q) > 0.31 * Math.abs(part.open)
  const jointAction = returning
    ? text('Return', '复位')
    : j?.spin
      ? text('Rotate', '转动')
      : part?.name === 'Jib'
        ? text('Raise arm', '抬起吊臂')
        : j?.slide
          ? text('Slide', '推拉')
          : text('Turn', '转动')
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
                  <RotateCcw size={15} /> {text('Try again', '重试')}
                </button>
              </>
            ) : (
              <>
                <span aria-live="polite">
                  {text('Loading', '正在载入')} {room.title.toLowerCase()} · {Math.floor(progress * 100)}%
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
                title={text('Match input camera (1)', '回到输入视角 (1)')}
                aria-label="Input camera"
                onClick={() => api.home()}
              >
                <Camera />
              </button>
              <button
                className="icon"
                title={text('View from above (2)', '俯视 (2)')}
                aria-label="View from above"
                onClick={() => api.home('plan')}
              >
                <Layers />
              </button>
              {live && (
                <button
                  className="icon"
                  title={text('Focus selection (F)', '聚焦所选物体 (F)')}
                  aria-label="Focus selection"
                  onClick={() => api.frame()}
                >
                  <Scan />
                </button>
              )}
              {document.fullscreenEnabled && (
                <button
                  className="icon"
                  title={text('Full screen', '全屏')}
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
                  ? (clothLabels[hover.role]?.[cn?1:0] || displayName(hover.name))
                  : selection || displayName(part.name)
                : 'Isaac Sim · ' + displayName(clip)}
            </div>
            {full && (
              <div className="d15-controls">
                <button className="btn" style={live && fixedSurface ? {display:'none'} : undefined} onClick={() => api.toggle()}>
                  {live
                    ? j
                      ? jointAction
                      : cloth ? clothAction : text('Push', '推动')
                    : sample.playing
                      ? text('Pause', '暂停')
                      : text('Play', '播放')}
                </button>
                <button className="btn" onClick={() => api.reset()}>
                  {text('Reset', '重置')}
                </button>
              </div>
            )}
          </>
        )}
      </div>
      <div className="details">
        <button className="exitScene d15-back" onClick={close}>
          <ArrowLeft size={16} /> {text('Back to compare', '返回对比')}
        </button>
        <h3>{room.title}</h3>
        <div className="tabs d15-modes">
          <button aria-pressed={live} disabled={!ready} onClick={goLive}>
            {text('Live physics', '实时交互')}
          </button>
          <button aria-pressed={!live} disabled={!ready} onClick={() => api.action(clip)}>
            {text('Isaac Sim replay', 'Isaac Sim 回放')}
          </button>
        </div>
        {ready ? (
          live ? (
            <>
              <div className="d15-caption">
                <span>
                  {j
                    ? j.slide
                      ? text('Prismatic joint', '直线关节')
                      : text('Revolute joint', '旋转关节')
                    : cloth ? text('Flexible fabric', '柔性织物')
                    : fixedSurface ? text('Attached fabric', '附着织物')
                      : part.focusKey && part.focusKey !== part.name ? text('Furniture frame', '所在框架')
                      : text('Free object', '自由物体')}
                </span>
                <output>
                  {j
                    ? display(sample.q, part)
                    : held ? liftHeight
                    : fixedSurface
                      ? text('Drag surface', '拖动表面')
                      : part.kg < 1
                        ? Math.round(part.kg * 1000) + ' g'
                        : +part.kg.toFixed(2) + ' kg'}
                </output>
              </div>
              <Parts api={api} selected={part} cn={cn} displayName={displayName} />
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
                      ? text('Break shot', '开球')
                      : cloth ? clothAction : text('Push', '推动')}
                </button>
                {j && (
                  <button className="btn" disabled={!sample.holding} onClick={() => api.release()}>
                    {text('Release', '松开')}
                  </button>
                )}
                <button className="btn" data-d15="reset" onClick={() => api.reset()}>
                  <RotateCcw />
                  {text('Reset', '重置')}
                </button>
              </div>
              {sample.cover ? (
                <div className="d15-controls">
                  <button className="btn" data-d15="access" onClick={() => api.openCover()}>
                    {accessLabel[sample.cover][cn ? 1 : 0]}
                  </button>
                </div>
              ) : (
                <p>
                  {cloth ? text(
                    'Drag any point to lift and fold the fabric. Release to let it fall. Shift-drag to slide it across the surface.',
                    '拖动任意位置提起布料，松手让它自然落下。按住 Shift 可沿支撑面移动。'
                  ) : cn && layered ? '床垫或底垫可能被盖住。先拖开上层织物，或单独查看受力形变。' : room.flex ? text(
                    'Press or pull fabric. Shift-drag to move its frame or rail. Drag empty space to orbit, scroll to zoom.',
                    '按住或拖动布面，松手看回弹。按住 Shift 拖动支架或帘轨。拖动空白处旋转，滚轮缩放。',
                  ) : text(
                    'Drag an object to move it. Drag empty space to orbit, or scroll to zoom. Double-click a part to focus.',
                    '拖动物体即可移动。拖动空白处旋转视角，滚轮缩放，双击物体聚焦。',
                  )}
                </p>
              )}
              {cn && part.focusKey && (
                <div className="d15-controls">
                  <a className="btn" data-d15="field" target="_blank" rel="noopener"
                     href={'./report/actors.html?field=1&measure=1#'+room.id+'/'+encodeURIComponent(part.focusKey)}>
                    单独查看实测形变 ↗
                  </a>
                </div>
              )}
              <small className="sceneStatus">{cloth ? text('XPBD cloth · MuJoCo rigid bodies', 'XPBD 布料 · MuJoCo 刚体') : room.flex ? text('MuJoCo · Live · approximate elasticity', 'MuJoCo · 实时交互 · 弹性近似') : text('MuJoCo · Live in your browser', 'MuJoCo · 浏览器实时仿真')}</small>
            </>
          ) : (
            <>
              <div className="d15-caption">
                <span>{text('Recorded motion', '动作回放')}</span>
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
                      {text('Pause', '暂停')}
                    </>
                  ) : (
                    <>
                      <Play />
                      {text('Play', '播放')}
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
                {text(
                  'Scrub the recording or orbit around the moving parts. Return to live physics to move them yourself.',
                  '拖动时间轴逐帧查看，拖动画面旋转视角。切换到实时交互后，可自己移动物体。',
                )}
              </p>
              <small className="sceneStatus">
                Isaac Sim 6.0 · {['Press','Lift','Quilt_lift'].includes(clip) ? text('FEM · 24 fps', '柔性回放 · 24 帧/秒') : text('PhysX · 30 fps recording', 'PhysX · 30 帧/秒录制')}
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
