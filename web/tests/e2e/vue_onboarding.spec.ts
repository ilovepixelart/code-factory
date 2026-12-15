import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { captureDesign, expect, git, serve, test } from './fixtures'

const verificationTimeout = 30_000

function project(root: string, broken = false) {
  mkdirSync(root, { recursive: true })
  git(root, 'init', '-b', 'main')
  writeFileSync(
    join(root, 'package.json'),
    JSON.stringify({
      name: 'sample',
      version: '1.0.0',
      private: true,
      scripts: { test: 'node test.js', check: 'npm run test' },
    }),
  )
  writeFileSync(
    join(root, 'package-lock.json'),
    JSON.stringify({
      name: 'sample',
      version: '1.0.0',
      lockfileVersion: 3,
      packages: { '': { name: 'sample', version: '1.0.0' } },
    }),
  )
  writeFileSync(
    join(root, 'test.js'),
    broken ? 'throw new Error("fixture failure")' : 'console.log("ok")',
  )
  git(root, 'add', '.')
  git(root, 'commit', '-m', 'Initial test')
  return join(root, '.code-factory', 'config.toml')
}

test('e2e_onboarding_reviews_then_applies_and_verifies_a_clean_checkout', async ({
  page,
}, info) => {
  const { served, stop } = await serve('empty')
  try {
    const root = info.outputPath('starter')
    const config = project(root)
    served.command(['track', root])
    await page.goto(`${served.url}/tickets`)
    const apply = page.getByRole('button', { name: 'Apply and verify starter' })
    await expect(apply).toBeVisible()
    await expect(page.getByText('Primary language · JavaScript')).toBeVisible()
    const preview = await page.getByText(/\[checks\]/).innerText()
    expect(preview).toContain('setup = "npm ci"')
    expect(preview).toContain('main = "npm run check"')
    expect(existsSync(config)).toBe(false)
    await captureDesign(page, 'onboarding-preview')
    await page.setViewportSize({ width: 390, height: 844 })
    await expect(apply).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390)
    await captureDesign(page, 'onboarding-mobile')
    await page.setViewportSize({ width: 1440, height: 960 })
    writeFileSync(join(root, 'test.js'), 'throw new Error("dirty checkout")')
    await apply.click()
    const result = page.getByLabel('Repository setup result')
    await expect(result).toContainText('passed', { timeout: verificationTimeout })
    await expect(result).toContainText(git(root, 'rev-parse', 'HEAD').slice(0, 8))
    expect(readFileSync(config, 'utf8').trim()).toBe(preview.trim())
    expect(readFileSync(join(root, 'test.js'), 'utf8')).toContain('dirty checkout')
    await expect(apply).toHaveCount(0)
    await captureDesign(page, 'onboarding-passed')
  } finally {
    await stop()
  }
})

test('e2e_onboarding_preserves_settings_and_recovers_on_a_new_commit', async ({ page }, info) => {
  const { served, stop } = await serve('empty')
  try {
    const root = info.outputPath('repair')
    const config = project(root, true)
    const original = '[checks]\nmain = "node test.js"\n'
    mkdirSync(join(root, '.code-factory'))
    writeFileSync(config, original)
    served.command(['track', root])
    await page.goto(`${served.url}/tickets`)
    await expect(page.getByText('Review only. Existing settings are preserved.')).toBeVisible()
    await expect(page.getByRole('button', { name: /Apply and verify/ })).toHaveCount(0)
    await captureDesign(page, 'onboarding-existing')
    const verify = page.getByRole('button', { name: 'Verify repair checks' })
    await verify.click()
    const result = page.getByLabel('Repository setup result')
    await expect(result).toContainText('failed', { timeout: verificationTimeout })
    await expect(page.getByText(/fixture failure/)).toBeVisible()
    await captureDesign(page, 'onboarding-failed')
    const incoming = await served.api('POST', '/api/tickets', {
      repository: 'repair',
      title: 'Incoming ticket during verification',
    })
    expect(incoming.status).toBe(201)
    const view = page.getByRole('button', { name: 'View incoming tickets' })
    await expect(view).toBeVisible()
    writeFileSync(join(root, 'test.js'), 'console.log("recovered")')
    git(root, 'commit', '-am', 'Fix the failing test')
    const tip = git(root, 'rev-parse', 'HEAD').slice(0, 8)
    await page.getByRole('button', { name: 'Scan again' }).click()
    await expect(page.getByText(tip, { exact: true })).toBeVisible()
    await verify.click()
    await expect(result).toContainText('passed', { timeout: verificationTimeout })
    await expect(result).toContainText(tip)
    expect(readFileSync(config, 'utf8')).toBe(original)
    await expect(page.getByText(/fixture failure/)).toHaveCount(0)
    await captureDesign(page, 'onboarding-recovered')
    await view.click()
    await expect(
      page.getByText('Incoming ticket during verification', { exact: true }),
    ).toBeVisible()
    await page.goto(`${served.url}/tickets#setup`)
    await expect(verify).toBeVisible()
  } finally {
    await stop()
  }
})
