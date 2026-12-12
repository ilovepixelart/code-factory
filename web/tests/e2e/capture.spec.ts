// The browser tests' Chromium and `code-factory shoot` (CF-240): scrollbars drawn, as the owner sees
// them, and a ticket's pages captured light and dark from the running board.

import { createHash } from 'node:crypto'
import { mkdirSync } from 'node:fs'
import type { APIRequestContext } from '@playwright/test'
import { expect, git, test, type Served } from './fixtures'

// An unstyled element that always scrolls: it takes scrollbar width only when the browser draws
// scrollbars. A styled one (the board's columns keep a gutter) takes width either way.
const DRAWN_BAR = `(() => {
  const probe = document.createElement('div')
  probe.style.cssText = 'overflow-y: scroll; width: 100px; height: 50px; scrollbar-color: auto'
  document.body.append(probe)
  const width = probe.offsetWidth - probe.clientWidth
  probe.remove()
  return width
})()`

test('e2e_the_test_browser_draws_scrollbars', async ({ page, served }) => {
  await page.goto(`${served.url}/tickets`)

  expect(
    await page.evaluate(DRAWN_BAR),
    'the test browser drew no scrollbar: launch it without --hide-scrollbars, and on macOS set Show scroll bars to Always',
  ).toBeGreaterThan(0)
})

// CF-482: a stalled action fails on its own, naming its locator, with most of the test limit
// left. 3.06 s is the slowest step of three full runs (frd.md); the bound is at least 3 times it.
test('e2e_an_action_gives_up_long_before_the_test_limit', ({ actionTimeout }, testInfo) => {
  expect(actionTimeout).toBeGreaterThanOrEqual(3 * 3_060)
  expect(actionTimeout).toBeLessThanOrEqual(testInfo.timeout / 4)
})

function trackSample(served: Served, root: string): string {
  mkdirSync(root, { recursive: true })
  git(root, 'init', '-b', 'main')
  git(root, 'commit', '--allow-empty', '-m', 'Initial tree')
  served.command(['track', root])
  return git(root, 'rev-parse', 'HEAD^{tree}')
}

async function captureImages(request: APIRequestContext, base: string, stem: string) {
  const images = []
  for (const theme of ['light', 'dark']) {
    const response = await request.get(`${base}/${stem}-${theme}.png`)
    expect(response.status()).toBe(200)
    expect(response.headers()['content-type']).toBe('image/png')
    const png = await response.body()
    expect(png.subarray(0, 8).toString('hex')).toBe('89504e470d0a1a0a')
    expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toStrictEqual([1600, 900])
    images.push(createHash('sha256').update(png).digest('hex'))
  }
  return images
}

test('e2e_shoot_captures_light_and_dark', async ({ served, request }, info) => {
  const tree = trackSample(served, info.outputPath('sample'))
  served.command(['shoot', 'sample', 'CF-1'])
  const [light, dark] = await captureImages(
    request,
    `${served.url}/api/captures/sample/CF-1/${tree}`,
    'tickets-sample-CF-1',
  )
  expect(light).not.toBe(dark)
})

test('e2e_shoot_scrolls_to_the_section_a_page_names', async ({ served, request }, info) => {
  // This case launches Chromium twice and exercises the missing-section timeout.
  test.slow()
  const tree = trackSample(served, info.outputPath('sample'))
  const setPage = async (section: string) => {
    const changed = await served.api('PATCH', '/api/tickets/sample/CF-1', {
      pages: `/flow#${section}`,
    })
    expect(changed.status).toBe(200)
  }
  await setPage('shipped-heading')
  served.command(['shoot', 'sample', 'CF-1'])
  const [light, dark] = await captureImages(
    request,
    `${served.url}/api/captures/sample/CF-1/${tree}`,
    'flow-shipped-heading',
  )
  expect(light).not.toBe(dark)
  await setPage('no-such-section')
  expect(() => served.command(['shoot', 'sample', 'CF-1'])).toThrow(
    '/flow shows no section with the id no-such-section',
  )
})
