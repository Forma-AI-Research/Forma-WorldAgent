import React, { useState, useEffect, useRef } from 'react'
import { Box, ChevronLeft, ChevronRight, ChevronsLeftRight, Maximize2, RotateCw } from 'lucide-react'
import Viewer from './Viewer.jsx'
import rooms from './rooms.json'
import './gallery.css'

const tabs = {
  Compare: 'compare',
  Input: 'input',
  Cycles: 'cycles',
  'Isaac RTX': 'rtx',
  'Top view': 'top',
  'Second angle': 'angle',
}
const modeNames = Object.keys(tabs)
const address = new URLSearchParams(location.search)
const initial = rooms.find((x) => x.id === address.get('scene')?.toUpperCase()) || rooms[0]
const initialMode = modeNames.find((k) => tabs[k] === address.get('view')) || 'Compare'
const asset = (room, k) => './demo15/' + room.id + '/' + k + '.webp?v=' + room.version

function Still({ room, mode, render, setRender, percent, setPercent }) {
  const compare = mode === 'Compare'
  const right = compare ? render : mode
  const [error, fail] = useState(false)
  const [retry, refresh] = useState(0)
  const src = (k) => asset(room, k) + (retry ? '&r=' + retry : '')
  if (error)
    return (
      <div className="d15-fallback">
        <span>Image unavailable</span>
        <button
          className="btn"
          onClick={() => {
            refresh((i) => i + 1)
            fail(false)
          }}
        >
          <RotateCw size={15} /> Try again
        </button>
      </div>
    )
  const output = (
    <img
      key={right}
      src={src(tabs[right])}
      alt={room.title + ' · ' + right}
      draggable="false"
      onError={() => fail(true)}
    />
  )
  if (!compare) return output
  return (
    <div className="compare" style={{ aspectRatio: room.w + '/' + room.h }}>
      {output}
      <img
        src={src('input')}
        alt={room.title + ' · Input'}
        draggable="false"
        style={{ clipPath: 'inset(0 ' + (100 - percent) + '% 0 0)' }}
        onError={() => fail(true)}
      />
      <div className="seam" style={{ left: percent + '%' }}>
        <span>
          <ChevronsLeftRight size={20} />
        </span>
      </div>
      <em style={{ opacity: percent < 16 ? 0 : 1 }}>Input</em>
      <em style={{ opacity: percent > 80 ? 0 : 1 }}>{right}</em>
      <input
        type="range"
        aria-label={'Compare input and ' + render}
        aria-valuetext={Math.round(percent) + '% input'}
        min="0"
        max="100"
        step=".25"
        value={percent}
        onChange={(e) => setPercent(Number(e.target.value))}
      />
      <div className="d15-switch" role="group" aria-label="Output renderer">
        {['Cycles', 'Isaac RTX'].map((k) => (
          <button key={k} aria-pressed={render === k} onClick={() => setRender(k)}>
            {k}
          </button>
        ))}
      </div>
    </div>
  )
}
export default function Gallery({ Heading, Tabs, Overlay }) {
  const [room, setRoom] = useState(initial)
  const [percent, setPercent] = useState(43)
  const [render, setRender] = useState(address.get('renderer') === 'rtx' ? 'Isaac RTX' : 'Cycles')
  const [mode, setMode] = useState(initialMode)
  const [exploring, explore] = useState(address.get('view') === '3d')
  const [zoom, expand] = useState(false)
  const strip = useRef(null),
    slot = useRef(null),
    enter = useRef(null)
  const [hasChanged, markChanged] = useState(false)
  const index = rooms.indexOf(room)
  function choose(item) {
    if (item === room && !exploring) return
    markChanged(true)
    explore(false)
    setRoom(item)
    setPercent(43)
    const top = slot.current.getBoundingClientRect().top
    if (top < 16 && !zoom) slot.current.scrollIntoView({ block: 'start' })
  }
  function exit() {
    explore(false)
    requestAnimationFrame(() => enter.current?.focus({ preventScroll: true }))
  }
  useEffect(() => {
    const list = strip.current,
      el = list.querySelector('[aria-pressed=true]')
    const x = el.getBoundingClientRect().left - list.getBoundingClientRect().left
    if (x < 0 || x + el.offsetWidth > list.clientWidth) {
      list.scrollBy({
        left: x - (list.clientWidth - el.offsetWidth) * 0.5,
        behavior: hasChanged ? 'smooth' : 'instant',
      })
    }
  }, [room, hasChanged])
  useEffect(() => {
    if (!hasChanged) return
    const url = new URL(location.href)
    if (!exploring || url.searchParams.get('scene') !== room.id) {
      url.searchParams.delete('replay')
      url.searchParams.delete('part')
    }
    url.searchParams.set('scene', room.id)
    const view = exploring ? '3d' : tabs[mode]
    if (view === 'compare') url.searchParams.delete('view')
    else url.searchParams.set('view', view)
    if (render === 'Isaac RTX') url.searchParams.set('renderer', 'rtx')
    else url.searchParams.delete('renderer')
    url.hash = 'worlds'
    history.replaceState(history.state, '', url)
  }, [room, exploring, mode, render, hasChanged])
  useEffect(() => {
    if (!exploring) return
    const target = slot.current
    target.querySelector('.exitScene')?.focus({ preventScroll: true })
    const box = target.querySelector('.stage').getBoundingClientRect()
    if (box.top < 70 || box.bottom > innerHeight) target.scrollIntoView({ block: 'start' })
    const escape = (e) => {
      if (e.key !== 'Escape' || document.querySelector('dialog[open]') || document.fullscreenElement) return
      const { top, bottom } = target.getBoundingClientRect()
      if (target.contains(e.target) || (e.target === document.body && bottom > 70 && top < innerHeight)) {
        markChanged(true)
        exit()
      }
    }
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [exploring])
  const aspect = mode === 'Top view' || mode === 'Second angle' ? 4 / 3 : room.w / room.h
  const preview = (
    <Still
      key={room.id + mode}
      {...{ room, mode, render, percent, setPercent }}
      setRender={(v) => {
        markChanged(true)
        setRender(v)
      }}
    />
  )
  const views = (
    <Tabs
      values={modeNames}
      value={mode}
      set={(v) => {
        markChanged(true)
        setMode(v)
      }}
    />
  )
  const step = (n) => choose(rooms[(index + n + rooms.length) % rooms.length])
  return (
    <section id="worlds" className="d15">
      <div className="wrap content">
        <div className="worldHeading">
          <Heading num="01" tag="Worlds">
            Scene <em>Gallery</em>
          </Heading>
          <span>
            {rooms.length} scenes <i /> {rooms.length} interactive worlds
          </span>
        </div>
        <div ref={slot} className="worldSlot">
          {exploring ? (
            <Viewer
              key={room.id}
              room={room}
              hidePressureTest
              poster={asset(room, 'cycles')}
              close={() => {
                markChanged(true)
                exit()
              }}
            />
          ) : (
            <div className="gallery">
              <div className="stage" style={{ aspectRatio: aspect }}>
                {preview}
                <button className="icon enlarge" aria-label="Expand comparison" onClick={() => expand(true)}>
                  <Maximize2 />
                </button>
              </div>
              <div className="details">
                <div className="eyebrow">
                  {room.origin} · {room.group}
                </div>
                <h3>{room.title}</h3>
                <p>{room.copy}</p>
                {views}
                <div className="pairs">
                  <div>
                    <b>{room.bodies}</b>Rigid bodies
                  </div>
                  {!!room.flex && <div><b>{room.flex}</b>Soft bodies</div>}
                  <div>
                    <b>{room.joints}</b>Joints
                  </div>
                </div>
                <button
                  className="btn primary"
                  ref={enter}
                  onClick={() => {
                    markChanged(true)
                    explore(true)
                  }}
                >
                  <Box /> Explore in 3D
                </button>
                <small className="sceneStatus">
                  Blender 4.5 · Isaac Sim 6.0{room.checked ? ' · Physics tested' : ''}
                </small>
              </div>
            </div>
          )}
        </div>
        <div className="rail">
          <button
            className="icon"
            aria-label="Previous scenes"
            onClick={() =>
              strip.current.scrollBy({ left: -strip.current.clientWidth * 0.82, behavior: 'smooth' })
            }
          >
            <ChevronLeft />
          </button>
          <div
            ref={strip}
            role="group"
            aria-label="Scene selection"
            onKeyDown={(e) => {
              if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return
              e.preventDefault()
              const i = [...strip.current.children].indexOf(e.target)
              const k = (i + (e.key === 'ArrowRight' ? 1 : -1) + rooms.length) % rooms.length
              strip.current.children[k].focus({ preventScroll: true })
              choose(rooms[k])
            }}
          >
            {rooms.map((r) => (
              <button
                data-scene={r.id}
                key={r.id}
                title={r.title}
                aria-pressed={room === r}
                onClick={() => choose(r)}
              >
                <img loading="lazy" src={asset(r, 'thumb')} alt="" />
                <span>{r.title}</span>
              </button>
            ))}
          </div>
          <button
            className="icon"
            aria-label="More scenes"
            onClick={() =>
              strip.current.scrollBy({ left: strip.current.clientWidth * 0.82, behavior: 'smooth' })
            }
          >
            <ChevronRight />
          </button>
        </div>
        <p className="galleryCredits">
          Nine input images come from{' '}
          <a href="https://huggingface.co/datasets/ShufanSun/harmony" target="_blank" rel="noreferrer">
            HARMONY300 (Sun et al., 2026)
          </a>
          . The three Easy scenes use renders from{' '}
          <a href="https://arxiv.org/abs/2011.09127" target="_blank" rel="noreferrer">
            3D-FRONT (Fu et al., 2021)
          </a>
          .
        </p>
        {zoom && (
          <Overlay close={() => expand(false)} title={room.title} full>
            <div className="d15-zoom">
              <div
                className="largePreview"
                style={{ aspectRatio: aspect, width: 'min(100%, ' + aspect * 73 + 'dvh)' }}
              >
                {preview}
              </div>
              <div className="d15-nav">
                <button className="icon" aria-label="Previous scene" onClick={() => step(-1)}>
                  <ChevronLeft />
                </button>
                {views}
                <button className="icon" aria-label="Next scene" onClick={() => step(1)}>
                  <ChevronRight />
                </button>
              </div>
            </div>
          </Overlay>
        )}
      </div>
    </section>
  )
}
