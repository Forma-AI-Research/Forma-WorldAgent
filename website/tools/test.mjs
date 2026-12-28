import { chromium } from 'playwright-core'
export const browser = await chromium.launch({
  channel: 'chrome',
  headless: true,
  args: ['--enable-unsafe-swiftshader', '--enable-webgl', '--ignore-gpu-blocklist'],
})
export const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 })
page.on('console', (m) => {
  if (['error', 'warning'].includes(m.type())) console.log(m.text().slice(0, 220))
})
page.on('pageerror', (e) => console.log(e.message, e.stack?.slice(0, 300)))
page.on('response', (r) => {
  if (r.status() > 399) console.log(r.status(), r.url())
})
await page.goto(process.env.TEST_URL || 'http://127.0.0.1:5197/Forma-WorldAgent/', { waitUntil: 'networkidle' })
export async function snap(name, wait = 200) {
  await page.waitForTimeout(wait)
  await page.screenshot({ path: 'tools/' + name + '.jpg', quality: 87 })
}
if (process.argv[1].split(/[\\/]/).pop() === 'test.mjs') {
  try {
    await snap('pc')
    await page.setViewportSize({ width: 390, height: 844 })
    await snap('mobile')
    await page.setViewportSize({ width: 1366, height: 768 })
    await snap('small')
    await page.locator('.jump').click()
    await page.getByRole('button', { name: 'Open fridge' }).click({ timeout: 5000 })
    await page.waitForSelector('aside', { timeout: 10000 })
    await snap('fridge', 1300)
    await page.getByText('Freezer bin', { exact: true }).first().click()
    await page.locator('aside .primary').click()
    await snap('bin', 1100)
    await page.getByLabel('Reset scene').click()
    await snap('room', 1200)
  } finally {
    await browser.close()
  }
}
