import { page as p, browser, snap } from './test.mjs'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const { scenes } = JSON.parse(readFileSync('benchmark.json', 'utf-8'))
const ids = Object.keys(scenes)
const methods = ['Ours','Artisan','Real2Worlds2Real','AHa-3D','REST3D']
const pages = [
  '#home',
  'https://physicalvision.github.io/artisan/',
  'https://real2worlds2real.github.io/',
  'https://kevinxu02.github.io/real2sim-indoor-site/aha3d/',
  'https://shirleymaxx.github.io/REST3D/',
]
const errors = []
p.on('pageerror', (e) => errors.push(e.message))
try {
  const area = p.locator('#results')
  await p.emulateMedia({ reducedMotion: 'reduce' })
  const move = () => area.evaluate((e) => e.scrollIntoView({ behavior: 'instant' }))
  await move()
  assert.equal(ids.length, 30)
  assert.equal(await area.locator('select').count(), 0)
  assert.deepEqual(await area.locator('.tabs button').allTextContents(), ['Cost', 'Time'])
  assert.equal(await area.locator('h2').textContent(), 'Reconstruction Quality And Efficiency')
  assert.match(await area.locator('.heading p').textContent(), /30 scenes from HARMONY300/)
  assert.equal(await area.locator('.heading a').getAttribute('href'), 'https://huggingface.co/datasets/ShufanSun/harmony/tree/main')
  assert.equal(await area.locator('tbody tr').count(), methods.length)
  assert.match(await area.locator('table + .benchmarkUpdate').innerText(), /Cost and build time are averages per scene/)
  assert.match(await area.locator('.benchmarkSummary').innerText(), /Forma-WorldAgent comes within 0\.004 of AHa-3D.*67%.*44%/)
  assert.equal(await area.locator('tbody sup, .previewNote').count(), 0)
  assert.doesNotMatch(await area.innerText(), /†|After the first scene|We’ll add results/)
  await snap('bench-pc')
  await p.setViewportSize({width:390,height:844})
  await move()
  await snap('bench-mobile')
  await p.setViewportSize({width:1440,height:900})
  assert.equal(await area.locator('details').count(), 0)
  assert.equal(await area.locator('.methodNote, .methodCoverage, tbody small').count(), 0)
  const links = area.locator('tbody a')
  assert.deepEqual(await links.allTextContents(), methods)
  assert.deepEqual(await links.evaluateAll(els => els.map(a => a.getAttribute('href'))), pages)
  assert.equal(await area.locator('tbody a[target="_blank"][rel~="noopener"]').count(), methods.length - 1)
  assert.equal(await area.locator('tbody a').first().getAttribute('target'), null)
  assert.equal(await p.locator('#home').count(), 1)
  for (const width of [1440, 1280, 1024, 926, 561, 401, 390, 360, 320]) {
    await p.setViewportSize({width,height:900})
    const layout = await area.locator('table').evaluate(table => {
      const row = table.tBodies[0].rows[0]
      return {
        height: row.offsetHeight,
        type: parseFloat(getComputedStyle(row.cells[1]).fontSize),
        fits: table.getBoundingClientRect().right <= table.parentElement.getBoundingClientRect().right,
      }
    })
    assert(layout.fits && layout.height <= 52, width+'px table layout')
    assert(layout.type >= (width >= 1280 ? 15 : 12))
  }
  await p.setViewportSize({width:1440,height:900})
  // Test fixtures stay in the intercepted browser response.
  let data = structuredClone(scenes)
  data[ids[0]].Ours = {status:'running'}
  await p.route('**/harmony-pilot.json', r => r.fulfill({json:{schema:1, scenes:data}}))
  async function reload(){
    await p.reload({waitUntil:'networkidle'})
    await move()
  }
  await reload()
  assert.equal(await area.locator('.sceneStrip button, select').count(),0)
  assert.equal(await area.locator('.methodPoint').count(),0)
  assert.equal(await area.locator('.benchmarkSummary').count(),0)
  assert.deepEqual(await area.locator('tbody td').allTextContents(), Array(methods.length * 3).fill('—'))
  // A stale snapshot can include methods that are no longer on the project page.
  data[ids[0]].Unlisted = {status:'PASS',costUsd:100,minutes:500,nClip:1}
  for (const [i,m] of methods.entries()) data[ids[0]][m]={status:'PASS',costUsd:i+1,minutes:15+i*10,nClip:0.25-i*.03}
  data[ids[1]].Ours={status:'REVIEW',costUsd:3,minutes:35,nClip:.15}
  data[ids[1]].Artisan={status:'PASS',costUsd:0,minutes:34,nClip:null}
  await reload()
  assert.deepEqual(await area.locator('.pointName').allTextContents(), methods)
  assert.equal(await area.locator('.benchmarkSummary').count(),0)
  assert.doesNotMatch(await area.textContent(), /Unlisted/)
  assert.deepEqual(await area.locator('tbody tr').first().locator('td').allTextContents(),['$2.00','25.0 min','0.200'])
  assert.deepEqual(await area.locator('tbody tr').nth(1).locator('td').allTextContents(),['$2.00','25.0 min','0.220'])
  assert.doesNotMatch(await area.innerText(), /\d+\/30 scenes|flagged for review/)
  await area.locator('tbody tr').last().locator('td').first().click()
  assert.equal(await area.locator('.methodPoint[aria-pressed="true"]').getAttribute('aria-label'), 'REST3D')
  await p.mouse.move(0, 0)
  await area.locator('.methodPoint').nth(1).press('Enter')
  assert.equal(await area.locator('tbody tr.active a').innerText(), 'Artisan')
  assert.equal(await area.locator('.projection').count(),1)
  const yPositions = () => area.locator('.methodPoint').evaluateAll(points=>points.map(el=>el.style.top))
  const original = await yPositions()
  for (const width of [1440,390,320]) {
    await p.setViewportSize({width,height:900})
    for (const axis of ['Cost','Time']){
      await area.getByText(axis,{exact:true}).first().click()
      assert.equal(await area.locator('.chartHead strong').textContent(), 'N-CLIP ↓')
      assert.deepEqual(await yPositions(), original)
      assert.equal(await area.locator('.axis').textContent(),axis==='Cost'?'Model cost (USD) ↓':'Build time (min) ↓')
      assert.doesNotMatch(await area.textContent(),/undefined|NaN|Visual score|Select a scene/)
      const overflow = await area.evaluate(e=>e.scrollWidth-e.clientWidth)
      assert(overflow<=1, width+'px overflow '+overflow)
    }
  }
  assert.deepEqual(errors,[])
  console.log('Pilot UI OK')
} finally { await browser.close() }
