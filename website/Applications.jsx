import React, { useEffect, useRef, useState } from 'react'
import { Bot, Box, ChevronDown, Maximize2, Minimize2, Pause, Play, RotateCcw } from 'lucide-react'
import './applications.css'

const views = [
  { file: 'simulation', label: 'Post-Training In Simulation', icon: Box },
  { file: 'real-robot', label: 'Zero-Shot Inference In The Real World', icon: Bot },
]
const duration = 120
const clock = (t) => Math.floor(t / 60) + ':' + String(Math.floor(t % 60)).padStart(2, '0')

function TransferPlayer() {
  const player = useRef(null)
  const videos = useRef([])
  const [time, setTime] = useState(0)
  const [playing, setPlaying] = useState(false)
  const [loading, setLoading] = useState(false)
  const [failed, setFailed] = useState(false)
  const [full, setFull] = useState(false)
  const finished = time >= duration
  const action = failed ? 'Retry' : playing ? 'Pause' : finished ? 'Replay' : 'Play both'
  const Action = failed || finished ? RotateCcw : playing ? Pause : Play

  useEffect(() => {
    const root = player.current
    const observer = new IntersectionObserver(([entry]) => {
      if (!entry.isIntersecting && !document.fullscreenElement) setPlaying(false)
    })
    observer.observe(root)
    const resize = () => setFull(document.fullscreenElement === root)
    const hide = () => {
      if (document.hidden) setPlaying(false)
    }
    document.addEventListener('fullscreenchange', resize)
    document.addEventListener('visibilitychange', hide)
    return () => {
      observer.disconnect()
      document.removeEventListener('fullscreenchange', resize)
      document.removeEventListener('visibilitychange', hide)
    }
  }, [])

  // Wait for both decoders after a seek or network stall so neither scene runs ahead.
  useEffect(() => {
    const pair = videos.current
    const pause = () => pair.forEach((video) => video.pause())
    if (!playing) {
      pause()
      setLoading(false)
      return
    }
    let active = true
    function resume() {
      if (pair.some((video) => video.ended)) return
      if (pair.some((video) => video.seeking || video.readyState < 3)) {
        setLoading(true)
        pause()
        return
      }
      setLoading(false)
      for (const video of pair) {
        if (!video.paused) continue
        video.play().catch((error) => {
          if (active && error.name !== 'AbortError') {
            setFailed(true)
            setPlaying(false)
          }
        })
      }
    }
    const events = ['waiting', 'canplay', 'seeking', 'seeked']
    for (const video of pair) {
      for (const event of events) video.addEventListener(event, resume)
      video.preload = 'auto'
    }
    resume()
    return () => {
      active = false
      for (const video of pair) {
        for (const event of events) video.removeEventListener(event, resume)
      }
      pause()
    }
  }, [playing])

  function seek(t) {
    if (t >= duration) setPlaying(false)
    setTime(t)
    for (const video of videos.current) {
      video.preload = 'auto'
      video.currentTime = t
    }
  }

  function toggle() {
    if (!playing && !full) {
      const bounds = player.current.getBoundingClientRect()
      const header = document.querySelector('header').offsetHeight
      if (bounds.top < header || bounds.bottom > innerHeight)
        player.current.scrollIntoView({ block: 'center', behavior: 'instant' })
    }
    if (failed) {
      setFailed(false)
      videos.current.forEach((video) => video.load())
      seek(time)
    } else if (finished) seek(0)
    setPlaying(!playing)
  }

  function updateTime() {
    const [simulation, robot] = videos.current
    if (simulation.seeking || robot.seeking || simulation.paused) return
    setTime(simulation.currentTime)
    if (Math.abs(simulation.currentTime - robot.currentTime) > 0.15)
      robot.currentTime = simulation.currentTime
  }

  return (
    <div className="transferPlayer" ref={player} role="group" aria-label="Synchronized robot videos">
      <div className="transferViews">
        {views.map(({ file, label, icon: Icon }, i) => (
          <figure className="transferView" key={file}>
            <video
              ref={(el) => {
                videos.current[i] = el
              }}
              muted
              playsInline
              preload="none"
              poster={'./applications/' + file + '.jpg'}
              aria-label={label}
              onTimeUpdate={i === 0 ? updateTime : undefined}
              onEnded={() => {
                // Leave both panels on the final frame even if one decoder finished first.
                const other = videos.current[1 - i]
                if (!other.ended && other.currentTime < duration) other.currentTime = duration
                setPlaying(false)
                setTime(duration)
              }}
            >
              <source src={'./applications/' + file + '.mp4?v=2'} type='video/mp4; codecs="avc1.640028"' />
              <source
                src={'./applications/' + file + '.webm'}
                type="video/webm"
                onError={() => {
                  setPlaying(false)
                  setFailed(true)
                }}
              />
            </video>
            <figcaption>
              <Icon size={16} />
              {label}
            </figcaption>
            <button className="transferHit" aria-label={action + ' · ' + label} onClick={toggle} />
          </figure>
        ))}
      </div>
      <div className="transferControls">
        <button className="transferPlay" onClick={toggle}>
          <Action size={16} fill={failed || finished ? 'none' : 'currentColor'} />
          {action}
        </button>
        <span className="transferTime">
          {clock(time)} <span>/ {clock(duration)}</span>
        </span>
        <input
          type="range"
          min="0"
          max={duration}
          step="0.1"
          value={time}
          style={{ '--progress': (100 * time) / duration + '%' }}
          aria-label="Seek both videos"
          aria-valuetext={clock(time) + ' of ' + clock(duration)}
          onChange={(event) => seek(event.target.valueAsNumber)}
        />
        <label className="transferSpeed">
          <select
            aria-label="Playback speed"
            defaultValue="1"
            onChange={(event) => {
              for (const video of videos.current) {
                video.defaultPlaybackRate = video.playbackRate = Number(event.target.value)
              }
            }}
          >
            {[0.5, 1, 1.5, 2].map((speed) => (
              <option key={speed} value={speed}>
                {speed}×
              </option>
            ))}
          </select>
          <ChevronDown size={14} />
        </label>
        {document.fullscreenEnabled && (
          <button
            className="transferExpand"
            aria-label={full ? 'Exit fullscreen' : 'View both videos fullscreen'}
            onClick={() => (full ? document.exitFullscreen() : player.current.requestFullscreen())}
          >
            {full ? <Minimize2 size={18} /> : <Maximize2 size={18} />}
          </button>
        )}
      </div>
      {(failed || loading) && (
        <span className="transferStatus" role="status">
          {failed ? 'Video unavailable. Select Retry to reload both views.' : 'Loading both views…'}
        </span>
      )}
    </div>
  )
}

export default function Applications({ Heading }) {
  return (
    <section id="applications">
      <div className="wrap content">
        <Heading
          num="06"
          tag="Applications"
          text="Data from Forma-WorldAgent helps embodied AI models transfer skills learned in simulation to real robots. Here, the robot moves a chair, picks up a box and places it in a cabinet."
        >
          Downstream: <em>Sim-To-Real</em> Embodied Learning
        </Heading>
        <TransferPlayer />
      </div>
    </section>
  )
}
