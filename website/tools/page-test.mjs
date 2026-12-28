import { page as p, snap, browser } from './test.mjs'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
const errors = []
p.on('pageerror', (e) => errors.push(e.message))
p.setDefaultTimeout(9000)
const board = p.locator('#dependencies')
const menu = p.getByLabel('Toggle navigation')
async function jump(id) {
  if (await menu.isVisible()) await menu.click()
  const link = p.locator('nav a[href="#' + id + '"]')
  await link.click()
  await p.waitForFunction((id) => document.querySelector('nav a[aria-current]')?.hash === '#' + id, id)
}
try {
  await p.addStyleTag({ content: 'html{scroll-behavior:auto!important}' })
  assert.equal(
    await p.locator('[download],a[href*="resources"],#resources,.brand,header img,footer img').count(),
    0,
  )
  assert.equal(await p.locator('a[href$=".zip"], a[href$=".mp4"]').count(), 0)
  assert.equal(await board.getByRole('button', { name: 'Explode' }).count(), 0)
  assert.equal(await p.locator('#overview video[controlslist="nodownload"]').count(), 1)
  const hero = p.locator('.paperLinks')
  assert.equal(await hero.locator('a').getAttribute('href'), 'https://github.com/Forma-AI-Research/Forma-WorldAgent')
  assert.equal(await hero.locator('a').innerText(), 'Code')
  assert.deepEqual(await hero.locator('button:disabled').allTextContents(), [
    'arXiv (Coming soon)',
    'Benchmark (Coming soon)',
  ])
  assert.doesNotMatch(await p.locator('body').innerText(), /Generated input|We’ll add results/i)
  await snap('rework-hero')
  for (const id of ['overview', 'worlds', 'dependencies', 'method', 'results', 'applications']) {
    await jump(id)
    await snap('rework-' + id, 550)
  }
  const notice = p.getByRole('link', { name: 'Third-party notices' })
  const response = await p.request.get(await notice.evaluate((a) => a.href))
  assert.equal(response.status(), 200)
  assert.match(response.headers()['content-type'], /^text\/plain/)
  const notices = await response.text()
  assert.match(notices, /non-commercial, open-source research project/)
  assert.match(notices, /3D-FRONT Data Sets Use License Agreement/)
  assert.match(notices, /6\.3 Sections 4-6 of this Agreement/)
  assert.match(notices, /Apache License/)
  const agreementPath = './licenses/3D-FRONT-Agreement.pdf'
  assert.ok(notices.includes(agreementPath))
  const agreement = await p.request.get(new URL(agreementPath, response.url()).href)
  assert.equal(agreement.status(), 200)
  assert.match(agreement.headers()['content-type'], /^application\/pdf/)
  const original = readFileSync(new URL('../public/' + agreementPath, import.meta.url))
  assert.deepEqual(await agreement.body(), original)
  await p.locator('footer a[href="#home"]').click()
  await p.waitForFunction(() => scrollY === 0)
  await jump('dependencies')
  for (const [index, seq] of [
    ['Left drawer', 'Right drawer', 'Cushions', 'Terrace', 'Journals'],
    ['Washer door', 'Drawers', 'Dryer door', 'Faucet', 'Cabinets'],
    ['Stove door', 'Ash pan', 'Lid', 'Curtains', 'Transoms'],
  ].entries()) {
    await board.locator('.roomChoices button').nth(index).click()
    const play = board.getByRole('button', { name: 'Play demo' })
    await play.click()
    for (const key of seq) {
      await board.locator('.depTabs strong').getByText(key, { exact: true }).waitFor()
      await board.locator('.motionReadout output').waitFor()
      assert.equal(await board.locator('.depNode[aria-pressed=true]').innerText(), key)
    }
    await play.waitFor()
    await board.locator('.objectTable').waitFor()
    console.log('demo complete', seq.join(', '))
  }
  await p.setViewportSize({ width: 390, height: 844 })
  await p.locator('.homeLink').click()
  await snap('rework-mob', 850)
  await jump('dependencies')
  await board.getByRole('button', { name: 'Play demo' }).click()
  await snap('rework-mob-demo', 900)
  await board.getByLabel('Inspect Ash pan').click()
  await board.getByRole('button', { name: 'Play demo' }).waitFor()
  await p.waitForTimeout(2200)
  assert.equal(await board.locator('.depTabs strong').innerText(), 'Ash pan')
  for (const width of [320, 375, 390, 680, 684, 768, 903, 1024, 1366]) {
    await p.setViewportSize({ width, height: 840 })
    assert.ok(
      await p.evaluate(
        () =>
          document.documentElement.scrollWidth <= innerWidth + 1 &&
          document.querySelector('.nav').getBoundingClientRect().right <= innerWidth,
      ),
    )
  }
  assert.deepEqual(errors, [])
  console.log('PASS')
} finally {
  await browser.close()
}
