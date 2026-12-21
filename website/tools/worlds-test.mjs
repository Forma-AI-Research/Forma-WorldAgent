import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { page as p, browser } from './test.mjs'
const scenes = JSON.parse(readFileSync('inspector-data.json'))
const errors = []
p.on('pageerror', (e) => errors.push(e.message))
const gallery = p.locator('#worlds .gallery')
const inspector = p.locator('#dependencies')
const photo = async (el, name) => {
  await el.evaluate((el) => el.scrollIntoView({ block: 'center', behavior: 'instant' }))
  await p.waitForTimeout(340)
  await el.screenshot({ path: 'tools/inspect-' + name + '.jpg', quality: 93 })
}
async function fit(width) {
  await p.setViewportSize({ width, height: width > 900 ? 950 : 844 })
  const overflow = await p.evaluate(() => document.documentElement.scrollWidth - innerWidth)
  assert.ok(overflow <= 1, 'page overflow at ' + width)
  const spills = await inspector
    .locator(
      '.depNode,.depBar,.physical,.depHeading,.roomChoices,.objectTable,.objectTable button,.physicalDetail dl',
    )
    .evaluateAll((els) =>
      els
        .filter((el) => el.scrollWidth > el.clientWidth + 1)
        .map((el) => [el.className, el.innerText, el.clientWidth, el.scrollWidth]),
    )
  assert.deepEqual(spills, [], 'Element overflow at ' + width + ' ' + JSON.stringify(spills))
}
try {
  p.setDefaultTimeout(11000)
  await p.emulateMedia({ reducedMotion: 'reduce' })
  await inspector.scrollIntoViewIfNeeded()
  for (const [n, id] of ['E2', 'M2', 'C2'].entries()) {
    if (process.env.GALLERY_ONLY) break
    const { edges, groups, bodies } = scenes[id]
    await inspector.locator('.roomChoices button').nth(n).click()
    await inspector.locator('.roomViewport canvas').waitFor()
    await inspector.locator('.roomPin').first().waitFor()
    await p.waitForTimeout(420)
    await photo(inspector.locator('.content'), id)
    assert.equal(await inspector.locator('.depNode').count(), Object.keys(groups).length)
    assert.equal(await inspector.locator('.graphEdges path').count(), edges.length)
    assert.equal(await inspector.locator('.roomEdges').count(), 0)
    assert.equal(await inspector.locator('.objectTable > div span').nth(1).innerText(), 'Material')
    const material = inspector
      .locator('.physicalDetail dl > div')
      .filter({ hasText: 'Material' })
      .locator('dd')
    for (const key of Object.keys(groups)) {
      const pin = inspector.locator('.roomPin').nth(Object.keys(groups).indexOf(key))
      await pin.press('Enter')
      const count = edges.filter(([a, b]) => a === key || b === key).length
      assert.equal(await inspector.locator('.roomEdges path').count(), count)
      assert.equal(await inspector.locator('.depNode').count(), count + 1)
      const first = bodies[groups[key][0]]
      assert.equal(await material.innerText(), first.materials.join(' · '))
      const mass = first.mass
      assert.equal(
        await inspector.locator('.physicalDetail dd').nth(1).innerText(),
        mass === null ? 'Fixed' : mass + ' kg',
      )
      if (groups[key].length > 1) {
        assert.equal(await inspector.locator('.physical select option').count(), groups[key].length)
        for (const part of groups[key].slice(1)) {
          await inspector.locator('.physical select').selectOption(part)
          assert.equal(await material.innerText(), bodies[part].materials.join(' · '))
          const kg = bodies[part].mass
          assert.equal(
            await inspector.locator('.physicalDetail dd').nth(1).innerText(),
            kg === null ? 'Fixed' : kg + ' kg',
          )
        }
        await inspector.locator('.physical select').selectOption(groups[key][0])
      }
      await inspector.getByText('Contact', { exact: true }).click()
      assert.equal(await material.innerText(), first.materials.join(' · '))
      if (first.joint) await inspector.getByRole('button', { name: 'Joint', exact: true }).click()
      if (['table', 'washer', 'stove', 'drawers'].includes(key))
        await photo(inspector.locator('.content'), id + '-' + key)
      await inspector.locator('.allObjects').click()
    }
    const art = inspector.locator('.plateArt')
    const name = { E2: 'Left drawer', M2: 'Washer door', C2: 'Stove door' }[id]
    const pin = art.getByRole('button', { name: 'Inspect ' + name, exact: true })
    await inspector.getByLabel('Reset 3D view').click()
    await p.waitForTimeout(280)
    const rect = await pin.boundingBox()
    await inspector.getByLabel('Show object markers').click()
    const canvas = art.locator('canvas')
    const bounds = await canvas.boundingBox()
    await canvas.click({
      position: { x: rect.x + rect.width / 2 - bounds.x, y: rect.y + rect.height / 2 - bounds.y },
    })
    const label = await inspector.locator('.depTabs strong').innerText()
    console.log(id, '3D hit', label)
    assert.equal(label, name)
    const reading = inspector.locator('.motionReadout output')
    await reading.waitFor()
    await p.waitForTimeout(400)
    console.log('Motion', await reading.innerText())
    assert.ok(parseFloat(await reading.innerText()) !== 0)
    await inspector.getByLabel('Show object markers').click()
    await photo(inspector.locator('.content'), id + '-active')
    await pin.click()
    await p.waitForTimeout(300)
    assert.equal(parseFloat(await reading.innerText()), 0)
    await inspector.getByRole('button', { name: 'Play demo' }).click()
    await inspector.locator('.demoSteps').waitFor()
    await photo(inspector.locator('.content'), id + '-demo')
    assert.equal(await inspector.locator('.depTabs strong').innerText(), name)
    await inspector.getByRole('button', { name: 'Stop demo' }).click()
    await pin.click()
    await p.waitForTimeout(260)
    // A marker near the orbit axis can stay almost still. Check all the
    // projected objects against the canvas, even if the page just scrolled.
    const locations = () =>
      art.locator('.roomPin').evaluateAll((pins) => pins.map((pin) => [pin.offsetLeft, pin.offsetTop]))
    const measure = await locations()
    const box = await canvas.boundingBox()
    await p.mouse.move(box.x + box.width * 0.45, box.y + box.height * 0.13)
    await p.mouse.down()
    await p.mouse.move(box.x + box.width * 0.65, box.y + box.height * 0.19, { steps: 6 })
    await p.mouse.up()
    await p.waitForTimeout(300)
    const rotated = await locations()
    const shifts = rotated.map(([x, y], i) => Math.hypot(x - measure[i][0], y - measure[i][1]))
    console.log('orbit shifts', shifts.map(Math.round))
    assert.ok(shifts.filter((distance) => distance > 5).length >= 4)
    assert.equal(await inspector.locator('.depTabs strong').innerText(), name)
    await inspector.getByLabel('Reset 3D view').click()
    await inspector.locator('.objectTable button').first().click()
    await inspector.locator('.allObjects').click()
    for (const width of [1024, 901, 800, 768, 390, 320]) {
      await fit(width)
      if ([390, 901].includes(width)) await photo(inspector.locator('.content'), id + '-' + width)
      if (width === 320) {
        await inspector
          .locator('.roomPin')
          .nth(id === 'E2' ? 3 : 2)
          .click()
        await fit(width)
        await photo(inspector.locator('.depBoard'), id + '-small-focus')
        await inspector.locator('.allObjects').click()
      }
    }
    await fit(1440)
  }
  const titles = JSON.parse(readFileSync('demo15/rooms.json'))
  const rail = p.locator('#worlds .rail [data-scene]')
  assert.deepEqual(
    await rail.allInnerTexts(),
    titles.map((r) => r.title),
  )
  assert.deepEqual(await p.locator('#worlds .galleryCredits a').allTextContents(), [
    'HARMONY300 (Sun et al., 2026)',
    '3D-FRONT (Fu et al., 2021)',
  ])
  for (const { id, group } of titles) {
    await p.locator('#worlds [data-scene="' + id + '"]').click()
    const source = ['Home', 'Industrial'].includes(group) ? 'Self-built' : 'HARMONY300'
    assert.equal(await gallery.locator('.details .eyebrow').innerText(), source + ' · ' + group)
  }
  for (const [i, name] of ['E2', 'M2', 'C2', 'I3'].entries()) {
    await p.locator('#worlds [data-scene="' + name + '"]').click()
    assert(!(await gallery.locator('.details').innerText()).includes(name))
    await p.mouse.move(1, 1)
    await gallery.evaluate((el) => el.scrollIntoView({ block: 'center', behavior: 'instant' }))
    const stage = gallery.locator('.stage')
    await stage.locator('input').press('ArrowRight')
    const saved = await stage.locator('input').inputValue()
    const before = await stage.boundingBox()
    await gallery.getByText('Explore in 3D').click()
    await gallery.getByLabel('Interactive part').waitFor({ timeout: 35000 })
    assert.equal(await p.locator('dialog[open]').count(), 0)
    const after = await stage.boundingBox()
    console.log(name, 'stage width', before.width, after.width, 'height', before.height, after.height)
    assert.ok(Math.abs(before.width - after.width) < 1)
    assert.ok(Math.abs(before.height - after.height) < 1)
    await photo(gallery, name)
    const parts = gallery.getByLabel('Interactive part')
    if (name === 'I3') {
      for (const key of ['Finger_L', 'Finger_R']) {
        await parts.selectOption(key)
        const limits = await gallery.getByLabel('Joint target').evaluate((el) => [+el.min, +el.max])
        assert.deepEqual(limits, [-0.033, 0.02])
      }
      await parts.selectOption('Shipping_carton')
    }
    await gallery.getByLabel('Focus selection').click()
    await gallery.locator('[data-d15="toggle"]').click()
    await p.waitForTimeout(350)
    await gallery.locator('[data-d15="reset"]').click()
    await photo(gallery, name + '-focused')
    if (!i) {
      for (const width of [1024, 901, 390, 320]) {
        await fit(width)
        await photo(gallery, name + width)
      }
      await fit(1440)
    }
    await gallery.locator('.exitScene').click()
    assert.equal(await gallery.locator('.compare').count(), 1)
    assert.equal(await stage.locator('input').inputValue(), saved)
    assert.equal(await gallery.locator('canvas').count(), 0)
  }
  await p.mouse.move(1, 1)
  await p.locator('.rail>div button').first().click()
  await gallery.getByText('Explore in 3D').click()
  await p.locator('.rail>div button').nth(3).click()
  assert.equal(await gallery.locator('.compare').count(), 1)
  assert.equal(await gallery.locator('.canvas').count(), 0)
  assert.deepEqual(errors, [])
  console.log('PASS')
} finally {
  await browser.close()
}
