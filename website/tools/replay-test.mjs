import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { page, browser } from './test.mjs'
const rooms = JSON.parse(readFileSync('demo15/rooms.json'))
const fabrics = {
  E1: ['Throw', 'Folded_sheet'],
  E2: ['Knit_throw'],
  M1: ['Merino', 'Quilt', 'Turn_down'],
  C1: ['Coverlet', 'Velour_quilt', 'Top_sheet'],
}
const errors = []
page.on('pageerror', (e) => errors.push(e.message))
page.on('response', (r) => {
  if (r.status() >= 400) errors.push(r.url())
})
const gallery = page.locator('#worlds')
const base = page.url().split('?')[0]
try {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.setViewportSize({ width: 1152, height: 800 })
  for (const { id, first, select, title, lifts } of rooms) {
    await page.goto(base + '?scene=' + id + '&view=3d&replay=first#worlds', { waitUntil: 'domcontentloaded' })
    const clip = gallery.getByLabel('Isaac Sim clip')
    await clip.waitFor({ timeout: 60000 })
    assert.equal(await clip.inputValue(), first, id)
    assert.equal(await clip.locator('option[value="Press"]').count(), 0)
    for (const lift of lifts) assert.equal(await clip.locator('option[value="' + lift + '"]').count(), 1)
    const replay = gallery.getByLabel('Replay time')
    const duration = Number(await replay.getAttribute('max'))
    assert(duration > 0)
    await replay.fill((duration / 2).toFixed(3))
    await gallery.getByText('Live physics', { exact: true }).click()
    const selector = gallery.getByLabel('Interactive part')
    await selector.waitFor()
    const options = selector.locator('optgroup[label^="Flexible fabrics"] option')
    const available = await options.evaluateAll((els) => els.map((el) => el.value))
    assert.deepEqual(available.sort(), [...(fabrics[id] ?? [])].sort())
    for (const fabric of available) {
      const lift = gallery.locator('[data-d15="toggle"]')
      await gallery.locator('[data-d15="reset"]').click()
      await selector.selectOption(fabric)
      await lift.click()
      await page.waitForFunction(() => {
        const value = document.querySelector('#worlds .d15-caption output')?.innerText
        return value?.endsWith(' cm') && parseFloat(value) > 1
      })
      await lift.click()
      await gallery.getByRole('button', { name: 'Lift fabric', exact: true }).first().waitFor()
      console.log(id, fabric, 'lift and release OK')
    }
    await selector.selectOption(select)
    await gallery.locator('[data-d15="toggle"]').click()
    await gallery.locator('[data-d15="reset"]').click()
    assert.equal(await gallery.locator('canvas').count(), 1)
    if (id === 'E1' || id === 'H2' || id === 'I3')
      await gallery.locator('.gallery').screenshot({ path: 'tools/replay-' + id + '.jpg' })
    console.log(id, title, first, select, 'OK')
  }
  assert.deepEqual(errors, [])
} finally {
  await browser.close()
}
