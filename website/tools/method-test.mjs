import { page as p, snap, browser } from './test.mjs'
import assert from 'node:assert/strict'
const failures = []
p.on('pageerror', (e) => failures.push(e.message))
const goto = async (sel) =>
  p.locator(sel).evaluate((e) => e.scrollIntoView({ block: 'center', behavior: 'instant' }))
const view = async (sel, name) => {
  await goto(sel)
  await p.waitForTimeout(300)
  await p.locator(sel).screenshot({ path: 'tools/' + name + '.jpg', quality: 90 })
}
try {
  p.setDefaultTimeout(20000)
  await p.addStyleTag({ content: 'html{scroll-behavior:auto !important}' })
  await snap('newpc')
  await view('.adaptive', 'repair')
  await view('.incremental', 'scope')
  const expected = {
    table: '1,2,1,7',
    left: '1,0,1,9',
    right: '1,0,1,9',
    sofa: '1,2,2,6',
    cushions: '1,0,1,9',
    throw: '1,0,1,9',
    nest: '1,0,1,9',
    side: '1,1,1,8',
    books: '1,0,1,9',
    terrace: '1,0,1,9',
    shell: '1,10,0,0',
  }
  assert.match(await p.locator('#build-time figcaption').innerText(), /City Apartment.*11 modules/)
  assert.equal(await p.locator('.partDot').count(), Object.keys(expected).length)
  assert.deepEqual(await p.locator('.partDot.rank2').evaluateAll((els) => els.map((e) => e.title)), ['Left drawer', 'Right drawer'])
  for (const [node, counts] of Object.entries(expected)) {
    await p.selectOption('#changeSeed', node)
    const actual = await p.locator('.scopekey strong').allTextContents()
    console.log(node, actual.join(','))
    assert.equal(actual.join(','), counts)
    assert.equal(await p.locator('.diagram path').count(), Number(actual[1]) + Number(actual[2]))
  }
  await p.getByRole('button', { name: 'Edit Sofa', exact: true }).click()
  assert.equal(await p.inputValue('#changeSeed'), 'sofa')
  await view('.incremental', 'sofa')
  await p.getByLabel('Reset dependency selection').click()
  assert.equal(await p.inputValue('#changeSeed'), 'table')
  // Hit the actual silhouettes with marker buttons hidden.
  await p.waitForFunction(() => document.querySelector('.diagram canvas')?.width > 1)
  const coords = await p
    .locator('.partDot')
    .evaluateAll((els) => els.map((el) => [parseFloat(el.style.left), parseFloat(el.style.top), el.title]))
  const canvas = p.locator('.diagram canvas')
  const size = await canvas.boundingBox()
  const hide = await p.addStyleTag({ content: '.partDot{pointer-events:none}' })
  for (const [x, y, name] of coords) {
    await canvas.click({ position: { x: (size.width * x) / 100, y: (size.height * y) / 100 } })
    assert.equal(await p.locator('#changeSeed option:checked').innerText(), name)
  }
  await hide.evaluate((el) => el.remove())
  await p.getByLabel('Reset dependency selection').click()
  const section = p.locator('.adaptive')
  assert.deepEqual(await p.locator('#method h2').allTextContents(), await p.locator('.workflowFigure strong').allTextContents())
  assert.deepEqual(await section.locator('.routes button > span:last-child').allTextContents(), ['Local Solve', 'Parameter Tuning', 'Module Rebuild'])
  assert.equal(await section.locator('.repairCode svg').count(), 3)
  const examples = ['entryDoor', 'floorLamp', 'dryer']
  assert.deepEqual(await section.locator('.repairLevel').allTextContents(), ['L1', 'L2', 'L3'])
  const images = section.locator('.repairFrame img')
  for (const [i, module] of examples.entries()) {
    await section.locator('.routes button').nth(i).click()
    await p.mouse.move(0, 0)
    await images.evaluateAll((els) => Promise.all(els.map((el) => el.decode())))
    assert.deepEqual(await section.locator('.repairLabel').allTextContents(), ['Original', 'Before', 'After'])
    const urls = await images.evaluateAll((els) => els.map((el) => el.getAttribute('src')))
    assert.deepEqual(
      urls,
      ['original.jpg', 'before.webp', 'after.webp'].map((k) => './method/' + module + '-' + k),
    )
    assert.equal(await section.locator('.routes [aria-pressed="true"] .repairLevel').textContent(), 'L' + (i + 1))
    assert.equal(await section.locator('.repairAxis').count(), 0)
    assert.equal(await section.locator('.reticle').count(), 0)
    assert.doesNotMatch(await p.locator('#method').innerText(), /\b(V\d+|R\d{3}|Revised)\b/i)
    await view('.adaptive', 'repair-example-' + i)
    assert.equal(await section.getByRole('group', { name: 'Image framing' }).count(), 0)
    const crops = await images.evaluateAll((els) => els.map((el) => el.style.transform))
    assert.ok(crops.every((style) => /scale\(1\./.test(style)))
    await section.locator('.repairView').first().click()
    const dialog = p.locator('dialog[open]')
    await dialog.waitFor()
    const zoom = dialog.locator('.repairFrame img')
    assert.equal(await zoom.getAttribute('src'), urls[0])
    await p.keyboard.press('ArrowRight')
    await p.waitForFunction(
      (url) => document.querySelector('dialog[open] .repairFrame img')?.getAttribute('src') === url,
      urls[1],
    )
    await dialog.getByRole('button', { name: 'After', exact: true }).click()
    assert.equal(await zoom.getAttribute('src'), urls[2])
    assert.equal(await dialog.getByRole('group', { name: 'Image framing' }).count(), 0)
    assert.equal(await zoom.evaluate((el) => el.style.transform), crops[2])
    await p.keyboard.press('Escape')
    await dialog.waitFor({ state: 'detached' })
    await p.waitForTimeout(440)
    assert(await images.evaluateAll((els) => els.every((el) => getComputedStyle(el).transform !== 'none')))
    console.log(module, 'three detail images and zoom OK')
  }
  for (const width of [1280, 1024, 768, 390, 360, 320]) {
    await p.setViewportSize({ width, height: 820 })
    if (width === 390) {
      await p.evaluate(() => scrollTo(0, 0))
      await snap('newmobile')
      await view('.adaptive', 'repMobile')
      await view('.incremental', 'incMobile')
    }
    await goto('.adaptive')
    const frames = await section
      .locator('.repairView')
      .evaluateAll((els) => els.map((el) => el.getBoundingClientRect().toJSON()))
    assert.equal(frames.length, 3)
    assert.equal(frames[1].top, frames[2].top)
    assert(frames[1].right <= frames[2].left)
    if (width >= 768) assert.equal(frames[0].top, frames[1].top)
    await goto('.diagram')
    await p.mouse.move(0, 0)
    const blocked = await p.locator('.partDot').evaluateAll((buttons) =>
      buttons
        .filter((el) => {
          const r = el.getBoundingClientRect()
          return !el.contains(document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2))
        })
        .map((el) => el.title),
    )
    assert.deepEqual(blocked, [])
    if (width === 320) {
      for (const [, , name] of coords) {
        await p.getByRole('button', { name: 'Edit ' + name, exact: true }).click()
        assert.equal(await p.locator('#changeSeed option:checked').innerText(), name)
      }
    }
    console.log('overflow', width, await p.evaluate(() => document.body.scrollWidth - innerWidth))
    assert.equal(await p.evaluate(() => document.body.scrollWidth - innerWidth), 0)
  }
  assert.equal(failures.length, 0)
  for (const width of [1440, 390]) {
    await p.setViewportSize({ width, height: 840 })
    for (const id of ['#method', '#build-time']) {
      const url = new URL(id, p.url()).href
      await p.goto('about:blank')
      await p.goto(url, { waitUntil: 'networkidle' })
      const heading = await p.locator(id + ' h2').first().boundingBox()
      assert.ok(heading.y >= 50 && heading.y < 300, id + ' deep link at ' + width)
    }
  }
} finally {
  await browser.close()
}
