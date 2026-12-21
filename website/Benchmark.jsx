import React, { useState, useLayoutEffect, useRef } from 'react'
import { ArrowUp, ArrowUpRight } from 'lucide-react'
import dataset from './benchmark.json'
import './benchmark.css'

const methods = [
  { name: 'Ours', color: '#215cf6', shape: 'diamond', href: '#home' },
  { name: 'Artisan', color: '#087c73', shape: 'circle', href: 'https://physicalvision.github.io/artisan/' },
  { name: 'Real2Worlds2Real', color: '#c05613', shape: 'square', href: 'https://real2worlds2real.github.io/' },
  { name: 'AHa-3D', color: '#bf315d', shape: 'hexagon', href: 'https://kevinxu02.github.io/real2sim-indoor-site/aha3d/' },
  { name: 'REST3D', color: '#42657d', shape: 'cross', href: 'https://shirleymaxx.github.io/REST3D/' },
]
const metrics = {
  costUsd: { tab: 'Cost', title: 'Model cost (USD) ↓', format: (n) => '$' + n.toFixed(2) },
  minutes: { tab: 'Time', title: 'Build time (min) ↓', format: (n) => n.toFixed(1) + ' min' },
  nClip: { tab: 'N-CLIP', title: 'N-CLIP ↓', format: (n) => n.toFixed(3) },
}
const scenes = Object.keys(dataset.scenes)
const keys = Object.keys(metrics)
const valid = (d) => d && ['PASS', 'REVIEW'].includes(d.status) &&
  keys.every((k) => Number.isFinite(d[k]) && d[k] >= 0) && d.minutes > 0 && d.nClip <= 2
function ResultSummary({ rows }) {
  // Only compare complete runs, using the same averages as the live table.
  if (rows.some((m) => m.count !== scenes.length)) return null
  const [ours, ...baselines] = rows
  const best = baselines.reduce((a, b) => a.nClip <= b.nClip ? a : b)
  const gap = Math.ceil((ours.nClip - best.nClip) * 1000) / 1000
  const savings = (key) => best[key] > 0 ? Math.round((1 - ours[key] / best[key]) * 100) : 0
  const cost = savings('costUsd'), time = savings('minutes')
  if (gap <= 0 || cost <= 0 || time <= 0) return null
  return (
    <span className="benchmarkSummary">
      Forma-WorldAgent comes within {gap.toFixed(3)} of {best.name}’s leading N-CLIP score while reducing
      model cost by <strong>{cost}%</strong> and build time by <strong>{time}%</strong>.
    </span>
  )
}

function ProjectLink({ method }) {
  const local = method.href.startsWith('#')
  const Icon = local ? ArrowUp : ArrowUpRight
  return (
    <a
      className="methodLink"
      href={method.href}
      target={local ? undefined : '_blank'}
      rel={local ? undefined : 'noopener noreferrer'}
      title={local ? 'Forma-WorldAgent project home' : method.name + ' project page (opens in a new tab)'}
      onClick={(event) => event.stopPropagation()}
    >
      {method.name}
      <Icon size={15} aria-hidden="true" />
    </a>
  )
}

function scale(rows, key) {
  const start = 0, count = 4
  const raw = (Math.max(...rows.map((r) => r[key]), 0.01) * 1.1) / count
  const power = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 7.5, 8, 10].find((n) => n * power >= raw) * power
  const ticks = Array.from({ length: count + 1 }, (_, i) => Number((start + i * step).toFixed(4)))
  return { ticks, interval: 100 / count, position: (n) => ((n - start) / (count * step)) * 100 }
}

// Pick the least crowded side of each marker using its actual label width.
// Leave the full method name in the table when a narrow plot has no free space.
function useLabels(ref, rows) {
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    function layout() {
      const w = el.clientWidth,
        h = el.clientHeight
      const points = [...el.querySelectorAll('.methodPoint')].map((point, i) => ({
        x: (rows[i].x * w) / 100,
        y: (rows[i].y * h) / 100,
        label: point.querySelector('.pointName'),
      }))
      const occupied = points.map(({ x, y }) => [x - 10, y - 10, x + 10, y + 10])
      // Place the most constrained names first, e.g. a long label at a plot edge.
      const labels = points
        .map(({ x, y, label }) => {
          const a = label.offsetWidth,
            b = label.offsetHeight
          const aligned = (side) => Math.max(1 - x, Math.min(w - x - a - 1, -a * side))
          const options = [
            [14, -b / 2],
            [-14 - a, -b / 2],
            ...[0.5, 0.85, 0.15, 1, 0].flatMap((side) => [
              [aligned(side), -b - 12],
              [aligned(side), 12],
            ]),
            [12, -b + 1],
            [-a - 12, -b + 1],
            [12, -1],
            [-a - 12, -1],
            ...[0.5, 1, 0].flatMap((side) => [
              [aligned(side), -b - 19],
              [aligned(side), 19],
            ]),
          ]
          const choices = options
            .map(([dx, dy]) => [x + dx, y + dy, x + dx + a, y + dy + b])
            .filter(
              ([l, t, r, d]) =>
                l >= 0 &&
                t >= 0 &&
                r <= w &&
                d <= h &&
                !occupied.some(([x0, y0, x1, y1]) => l < x1 && r > x0 && t < y1 && d > y0),
            )
          return { x, y, label, choices }
        })
        .sort((a, b) => a.choices.length - b.choices.length)
      for (const { x, y, label, choices } of labels) {
        label.style.visibility = 'hidden'
        for (const [l, t, r, d] of choices) {
          if (occupied.some(([x0, y0, x1, y1]) => l < x1 && r > x0 && t < y1 && d > y0)) continue
          occupied.push([l - 3, t - 2, r + 3, d + 2])
          label.style.transform = 'translate(' + (l - x) + 'px,' + (t - y) + 'px)'
          label.style.visibility = 'visible'
          break
        }
      }
    }
    const ro = new ResizeObserver(layout)
    ro.observe(el)
    layout()
    document.fonts.ready.then(() => {
      if (el.isConnected) layout()
    })
    return () => ro.disconnect()
  }, [ref, rows])
}

export default function Benchmark({ Tabs }) {
  const [axis, setAxis] = useState('Cost')
  const [selected, select] = useState('Ours')
  const [hover, preview] = useState(null)
  const ref = useRef(null)
  const xKey = axis === 'Time' ? 'minutes' : 'costUsd'
  const yKey = 'nClip'
  const [data, update] = useState(dataset.scenes)
  const [offline, setOffline] = useState(false)
  React.useEffect(() => {
    const controller = new AbortController()
    async function refresh() {
      try {
        const res = await fetch('./harmony-pilot.json', { cache: 'no-store', signal: controller.signal })
        const obj = await res.json()
        if (!res.ok || obj.schema !== 1 || Object.keys(obj.scenes).length !== scenes.length ||
          !scenes.every((id) => obj.scenes[id] && typeof obj.scenes[id] === 'object')) throw Error()
        update(obj.scenes)
        setOffline(false)
      } catch {
        if (!controller.signal.aborted) setOffline(true)
      }
    }
    refresh()
    const timer = setInterval(refresh, 60000)
    return () => { controller.abort(); clearInterval(timer) }
  }, [])
  const { x, y, rows, points } = React.useMemo(() => {
    const rows = methods.map((m) => {
      const done = scenes.map((id) => data[id][m.name]).filter(valid)
      const count = done.length
      const values = count ? Object.fromEntries(keys.map((k) =>
        [k, done.reduce((sum, d) => sum + d[k], 0) / count])) : {}
      return { ...m, ...values, count }
    })
    const measured = rows.filter((m) => m.count)
    const x = scale(measured, xKey), y = scale(measured, yKey)
    const points = measured.map((row) => ({ ...row, x: x.position(row[xKey]), y: 100 - y.position(row[yKey]) }))
    return { x, y, rows, points }
  }, [xKey, yKey, data])
  const current = rows.find((m) => m.name === (hover ?? selected))
  const marker = points.find((m) => m.name === current.name)
  useLabels(ref, points)
  function actions(m) {
    return {
      'aria-pressed': selected === m.name,
      onMouseEnter: () => preview(m.name),
      onMouseLeave: () => preview(null),
      onFocus: () => preview(m.name),
      onBlur: () => preview(null),
      onClick: () => {
        select(m.name)
        preview(null)
      },
    }
  }
  return (
    <>
      <div className="between resultsTop">
        <Tabs values={['Cost', 'Time']} value={axis} set={setAxis} />
      </div>
      {offline && <p role="status">Results could not be refreshed. Please try again later.</p>}
      <div className="benchmark" style={{ '--accent': current.color }}>
        <div className="chart">
          {!points.length ? (
            <p className="benchmarkEmpty" role="status">Method averages will appear once all three metrics are available.</p>
          ) : <>
          <div className="between chartHead">
            <strong>{metrics[yKey].title}</strong>
            <span>Mean over measured scenes</span>
          </div>
          <div
            className="plot"
            ref={ref}
            role="group"
            aria-label={'Mean N-CLIP vs. ' + axis}
            style={{ backgroundSize: x.interval + '% ' + y.interval + '%' }}
          >
            {x.ticks.map((n, i) => (
              <span className="xl" key={i} style={{ left: i * x.interval + '%' }}>
                {xKey === 'costUsd' ? '$' : ''}
                {n}
              </span>
            ))}
            {y.ticks.map((n, i) => (
              <span className="yl" key={i} style={{ bottom: i * y.interval + '%' }}>
                {n}
              </span>
            ))}
            {marker && <i className="projection" style={{ width: marker.x + '%', height: 100 - marker.y + '%' }} />}
            {points.map((m) => (
              <button
                key={m.name}
                {...actions(m)}
                className={'methodPoint' + (current.name === m.name ? ' active' : '')}
                style={{ '--point': m.color, left: m.x + '%', top: m.y + '%' }}
                aria-label={m.name}
                aria-description={keys.map((k) => metrics[k].tab + ' ' + metrics[k].format(m[k])).join(', ')}
              >
                <i className={'marker ' + m.shape} />
                <span className="pointName">{m.name}</span>
              </button>
            ))}
          </div>
          <strong className="axis">{metrics[xKey].title}</strong>
          </>}
        </div>
        <div className="benchReadout">
          <table aria-label="Method comparison">
            <thead>
              <tr>
                <th>Method</th>
                <th>Cost ↓</th>
                <th>Time ↓</th>
                <th>N-CLIP ↓</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((m) => (
                <tr
                  key={m.name}
                  className={m.name === current.name ? 'active' : ''}
                  style={{ '--point': m.color }}
                  onMouseEnter={() => preview(m.name)}
                  onMouseLeave={() => preview(null)}
                  onFocus={() => preview(m.name)}
                  onBlur={() => preview(null)}
                  onClick={() => select(m.name)}
                >
                  <th scope="row">
                    <div className="methodCell">
                      <i className={'marker ' + m.shape} aria-hidden="true" />
                      <ProjectLink method={m} />
                    </div>
                  </th>
                  {keys.map((k) => (
                    <td key={k}>{m.count ? metrics[k].format(m[k]) : '—'}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="benchmarkUpdate">
            <ResultSummary rows={rows} />
            Cost and build time are averages per scene. Lower values are better for all three metrics.
          </p>
        </div>
      </div>
    </>
  )
}
