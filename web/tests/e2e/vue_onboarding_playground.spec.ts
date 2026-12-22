import { existsSync, mkdtempDisposableSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import type { Page } from '@playwright/test'
import { captureDesign, expect, git, serve, test } from './fixtures'
import { createProject, projects } from './onboardingProjects'

const manual = process.env.CODE_FACTORY_PLAYGROUND === 'interactive'
const reset = 'Reset playground'
const finish = 'Finish playground'

// Only the disposable browser has controls. The application exposes no reset endpoint.
async function controls(page: Page) {
  await page.addInitScript(
    ([again, done]) => {
      if (window !== window.top || location.hostname !== '127.0.0.1') return
      window.addEventListener('DOMContentLoaded', () => {
        const bar = document.createElement('aside')
        bar.setAttribute('aria-label', 'Playground controls')
        bar.style.cssText =
          'position:fixed;bottom:12px;right:16px;display:flex;gap:8px;z-index:1000;background:#142036;color:white;border-radius:10px;padding:10px;font:14px system-ui'
        for (const [label, hash] of [
          [again, 'reset-playground'],
          [done, 'finish-playground'],
        ] as const) {
          const button = document.createElement('button')
          button.type = 'button'
          button.textContent = label
          button.style.cssText =
            'cursor:pointer;padding:5px 10px;border:1px solid #8191ae;border-radius:6px'
          button.onclick = () => {
            bar.textContent =
              hash === 'reset-playground' ? 'Preparing fresh projects…' : 'Closing playground…'
            location.hash = hash
          }
          bar.append(button)
        }
        document.body.append(bar)
      })
    },
    [reset, finish] as const,
  )
}

async function round(page: Page, first: boolean) {
  using temporary = mkdtempDisposableSync(join(tmpdir(), 'factory-playground-'))
  const root = temporary.path
  const { served, stop } = await serve('empty')
  try {
    for (const [name, files] of Object.entries(projects)) {
      const path = join(root, name)
      createProject(path, files)
      const result = await served.api('POST', '/api/repositories', { path })
      expect(result.status, JSON.stringify(result.json)).toBe(201)
    }
    await page.goto(served.url + '/tickets#setup')
    await expect(page.getByRole('button', { name: 'ambiguous', exact: true })).toBeVisible()
    await expect(page.getByText('first/package.json', { exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: /Apply and verify/ })).toHaveCount(0)
    await page.getByRole('button', { name: 'javascript', exact: true }).click()
    const apply = page.getByRole('button', { name: 'Apply and verify javascript' })
    await expect(apply).toBeVisible()
    await expect(page.getByLabel('Repository setup result')).toHaveCount(0)
    const config = join(root, 'javascript', '.code-factory', 'config.toml')
    expect(existsSync(config)).toBe(false)
    await captureDesign(page, 'playground')
    if (!manual) {
      if (first) {
        await apply.click()
        const result = page.getByLabel('Repository setup result')
        await expect(result).toContainText('passed', { timeout: checkTimeout })
        await expect(result).toContainText(
          git(join(root, 'javascript'), 'rev-parse', 'HEAD').slice(0, 8),
        )
        expect(existsSync(config)).toBe(false)
        const saved = await served.api('GET', '/api/projects/javascript/settings')
        expect(saved.json).toMatchObject({
          revision: 1,
          config: expect.stringContaining('main = "npm run check"'),
        })
      }
      await page.getByRole('button', { name: first ? reset : finish }).click()
    }
    await page.waitForURL(/#(reset|finish)-playground$/, { timeout: untilUserAction })
    return { restart: page.url().endsWith('#reset-playground'), root, schema: served.schema }
  } finally {
    await stop()
  }
}

const untilUserAction = 0
const checkTimeout = 60_000

test('e2e_onboarding_playground_starts_fresh_on_reset', async ({ page }) => {
  test.slow()
  await page.setContent(`
    <title>Code Factory playground</title>
    <main style="font:16px system-ui;max-width:36rem;margin:14vh auto;padding:2rem;color:#142036">
      <h1>Code Factory playground</h1>
      <p role="status">Preparing ${String(Object.keys(projects).length)} disposable Git repositories and a private test board…</p>
      <progress aria-label="Preparing the playground"></progress>
      <p>Once the board opens, choose a project and try <b>Apply and verify</b>.
      Use <b>Reset playground</b> for a fresh round or <b>Finish playground</b> to clean up.</p>
    </main>`)
  await controls(page)
  let previous = ''
  let restart = true
  let rounds = 0
  while (restart) {
    const result = await round(page, previous === '')
    expect(existsSync(result.root)).toBe(false)
    expect(result.schema).not.toBe(previous)
    previous = result.schema
    rounds++
    restart = result.restart
  }
  expect(manual || rounds === 2).toBe(true)
})
