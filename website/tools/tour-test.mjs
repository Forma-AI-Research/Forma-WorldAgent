import assert from 'node:assert/strict'
import { page as p, browser } from './test.mjs'
const errors = []
p.on('pageerror', (e) => errors.push(e.message))
const tour = p.locator('#overview')
const v = tour.locator('video')
async function capture(name) {
  await tour.evaluate((el) => el.scrollIntoView({ block: 'center', behavior: 'instant' }))
  await p.waitForTimeout(450)
  await tour.locator('.content').screenshot({ path: 'tools/inspect-' + name + '.jpg', quality: 91 })
}
try {
  p.setDefaultTimeout(12000)
  await tour.scrollIntoViewIfNeeded()
  await tour.locator('.tourInput img').evaluate((el) => el.decode())
  assert.equal(await tour.locator('.tourInput img').getAttribute('src'), './tour/Home.webp')
  await capture('tour')
  await tour.locator('.filmCover').click()
  await p.waitForFunction(() => document.querySelector('.reel video').currentTime > 0.1)
  console.log(await v.evaluate((el) => [el.currentSrc, el.duration, el.videoWidth]))
  assert.ok(await v.evaluate((el) => el.duration >= 59.9 && el.duration <= 60.1))
  assert.ok(await v.evaluate((el) => el.muted && el.captureStream().getAudioTracks().length === 0))
  for (const [i, t] of [0, 4, 9.8, 19.5, 28.8, 33.1, 35, 44.4, 49.9].entries()) {
    await tour.locator('.chapters button').nth(i).click()
    await p.waitForFunction((t) => {
      const el = document.querySelector('.reel video')
      return !el.paused && !el.seeking && el.currentTime >= t && el.currentTime < t + 2
    }, t)
  }
  await tour.locator('.tourInput').click()
  const img = p.locator('dialog[open] .tourOriginal')
  await img.waitFor()
  assert.equal(
    await img.evaluate(async (el) => {
      await el.decode()
      return el.naturalWidth
    }),
    1536,
  )
  assert.equal(await v.evaluate((el) => el.paused), true)
  await p.keyboard.press('Escape')
  await img.waitFor({ state: 'hidden' })
  for (const width of [1024, 903, 768, 390, 320]) {
    await p.setViewportSize({ width, height: 850 })
    assert.ok(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
    await capture('tour' + width)
  }
  await tour.locator('.chapters button').nth(3).click()
  await p.waitForFunction(
    () =>
      document.querySelector('.reel video').currentTime > 19.55 &&
      document.querySelector('.reel video').currentTime < 22,
  )
  await p.locator('#dependencies').evaluate((el) => el.scrollIntoView({ behavior: 'instant' }))
  await p.waitForFunction(() => document.querySelector('.reel video').paused)
  assert.deepEqual(errors, [])
  console.log('PASS')
} finally {
  await browser.close()
}
