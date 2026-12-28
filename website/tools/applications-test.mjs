import assert from 'node:assert/strict'
import { page, browser } from './test.mjs'

const errors = []
page.on('pageerror', (e) => errors.push(e.message))
const section = page.locator('#applications')
const videos = section.locator('video')
const player = section.locator('.transferPlayer')
const play = section.locator('.transferPlay')
const seek = section.getByRole('slider')
const labels = ['Post-Training In Simulation', 'Zero-Shot Inference In The Real World']
const go = () => section.evaluate((e) => e.scrollIntoView({ behavior: 'instant' }))
const waitForPair = async (t, playing) => {
  await page.waitForFunction(
    ([t, playing]) => {
      const [a, b] = document.querySelectorAll('#applications video')
      return (
        [a, b].every((v) => !v.seeking && v.readyState >= 2 && v.paused !== playing && v.currentTime >= t) &&
        Math.abs(a.currentTime - b.currentTime) < 0.2
      )
    },
    [t, playing],
  )
}
try {
  page.setDefaultTimeout(9000)
  await page.addStyleTag({ content: 'html{scroll-behavior:auto!important}' })
  await page.locator('nav a[href="#applications"]').click()
  await page.locator('nav a[href="#applications"][aria-current]').waitFor()
  assert.equal(await section.locator('h2').textContent(), 'Downstream: Sim-To-Real Embodied Learning')
  assert.deepEqual(await section.locator('figcaption').allTextContents(), labels)
  assert.equal(await videos.count(), 2)
  assert.deepEqual(await videos.evaluateAll((els) => els.map((v) => v.preload)), ['none', 'none'])
  await videos.evaluateAll((els) =>
    Promise.all(
      els.map((el) => {
        const img = new Image()
        img.src = el.poster
        return img.decode()
      }),
    ),
  )
  for (const width of [1440, 1161, 981, 768, 681, 390, 320]) {
    await page.setViewportSize({ width, height: 900 })
    await go()
    const [a, b] = await videos.evaluateAll((els) => els.map((v) => v.getBoundingClientRect().toJSON()))
    if (width > 680) assert(a.right < b.left && a.top === b.top)
    else assert(a.bottom < b.top)
    assert(
      await section
        .locator('figure')
        .evaluateAll((els) =>
          els.every(
            (f) =>
              f.querySelector('video').getBoundingClientRect().bottom <=
              f.querySelector('figcaption').getBoundingClientRect().top,
          ),
        ),
    )
    assert(
      await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
      width + 'px overflow',
    )
    if ([1440, 390].includes(width))
      await section
        .locator('.content')
        .screenshot({ path: 'tools/applications-' + width + '.jpg', quality: 91 })
  }
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByLabel('Toggle navigation').click()
  await page.locator('nav a[href="#applications"]').click()
  await section.locator('.transferHit').first().click()
  await waitForPair(0.35, true)
  assert.ok(
    await videos.evaluateAll((els) => els.every((v) => v.muted && v.captureStream().getAudioTracks().length === 0)),
  )
  assert(await player.evaluate((e) => e.getBoundingClientRect().bottom <= innerHeight + 1))
  assert.deepEqual(await videos.evaluateAll((els) => els.map((v) => Math.round(v.duration))), [120, 120])
  await section.locator('.transferHit').last().click()
  await waitForPair(0.35, false)
  await seek.press('Home')
  await waitForPair(0, false)
  await seek.click()
  await waitForPair(59, false)
  await section.getByLabel('Playback speed').selectOption('2')
  assert.deepEqual(await videos.evaluateAll((els) => els.map((v) => v.playbackRate)), [2, 2])
  await play.click()
  await waitForPair(61, true)
  await page.setViewportSize({ width: 1440, height: 900 })
  await go()
  await seek.click({ position: { x: 50, y: 16 } })
  await waitForPair(7, true)
  if (await page.evaluate(() => document.fullscreenEnabled)) {
    await section.locator('.transferExpand').click()
    await page.locator('.transferPlayer:fullscreen').waitFor()
    await section.locator('.transferExpand').click()
    await page.waitForFunction(() => !document.fullscreenElement)
  }
  await seek.press('End')
  await section.getByRole('button', { name: 'Replay', exact: true }).waitFor()
  await waitForPair(119.99, false)
  await play.click()
  await waitForPair(0.2, true)
  assert(await videos.first().evaluate((v) => v.currentTime < 5))
  await page.locator('nav a[href="#results"]').click()
  await waitForPair(0.2, false)
  const url = new URL('#applications', page.url()).href
  for (const [width, height] of [[1440, 900], [820, 1180], [390, 844]]) {
    await page.goto('about:blank')
    await page.setViewportSize({ width, height })
    await page.goto(url, { waitUntil: 'networkidle' })
    await page.locator('nav a[href="#applications"][aria-current]').waitFor({ state: 'attached' })
    const top = (await section.locator('h2').boundingBox()).y
    assert(top >= 50 && top < height / 2, 'Applications link at ' + width + 'px, heading y=' + top)
  }
  assert.deepEqual(errors, [])
  console.log(
    'Applications OK: desktop, mobile, captions, playback, seek, rate, fullscreen, replay, auto-pause and direct link',
  )
} finally {
  await browser.close()
}
