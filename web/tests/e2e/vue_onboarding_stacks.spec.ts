import { existsSync, writeFileSync } from 'node:fs'
import { captureDesign, expect, git, serve, test } from './fixtures'
import { createProject, projects } from './onboardingProjects'

const stacks = [
  ['python', 'Python', 'pyproject.toml', 'pytest'],
  ['typescript', 'TypeScript', 'package.json', 'npm run check'],
  ['go', 'Go', 'go.mod', 'GOCACHE=$PWD/.cache/go-build go test ./...'],
  ['rust', 'Rust', 'Cargo.toml', 'cargo test'],
  ['mixed', 'TypeScript', 'web/package.json', 'cd ./web && npm run check'],
] as const

const expectedSetup = {
  python: 'command = "pytest"',
  typescript: 'setup = "npm ci"',
  go: 'command = "GOCACHE=$PWD/.cache/go-build go test ./..."',
  rust: 'command = "cargo test"',
  mixed: 'setup = "cd ./web && npm ci"',
}
const checkTimeout = 60_000
for (const [name, language, manifest, command] of stacks) {
  test(`e2e_onboarding_verifies_${name}`, async ({ page }, info) => {
    test.slow()
    const { served, stop } = await serve('empty')
    try {
      const root = info.outputPath(name)
      const config = createProject(root, projects[name])
      served.command(['track', root])
      await page.goto(served.url + '/tickets')
      await expect(page.getByText('Primary language · ' + language)).toBeVisible()
      await expect(page.getByText('Recommended settings for ' + manifest)).toBeVisible()
      const preview = page.getByText(/\[checks\]/)
      await expect(preview).toContainText(`main = "${command}"`)
      await expect(preview).toContainText(expectedSetup[name])
      expect(existsSync(config)).toBe(false)
      await captureDesign(page, 'setup-' + name)
      await page.getByRole('button', { name: 'Apply and verify ' + name }).click()
      const result = page.getByLabel('Repository setup result')
      await expect(result).toContainText(/passed|failed|lost|no.verdict/, { timeout: checkTimeout })
      await captureDesign(page, 'verified-' + name)
      expect(await result.innerText(), await page.getByRole('main').innerText()).toContain('passed')
      await expect(result).toContainText(git(root, 'rev-parse', 'HEAD').slice(0, 8))
      expect(existsSync(config)).toBe(false)
      const saved = await served.api('GET', `/api/projects/${name}/settings`)
      expect(saved.status).toBe(200)
      expect((saved.json as { config: string }).config).toContain(`main = "${command}"`)
    } finally {
      await stop()
    }
  })
}

test('e2e_onboarding_rescans_host_requirements_after_config_repair', async ({ page }, info) => {
  const { served, stop } = await serve('empty')
  try {
    const root = info.outputPath('preflight')
    const config = createProject(root, projects.preflight)
    served.command(['track', root])
    await page.goto(served.url + '/tickets')
    const missing = page.getByText(/Missing tools · container engine/)
    await expect(missing).toBeVisible()
    await expect(page.getByText(/Node packages are declared/)).toBeVisible()
    await expect(page.getByText(/private packages/)).toBeVisible()
    await expect(page.getByRole('main')).not.toContainText('unavailable-playground-engine')
    await captureDesign(page, 'environment-warning')
    writeFileSync(config, '[checks]\nmain = "node test.js"\n')
    await page.getByRole('button', { name: 'Scan again' }).click()
    await expect(page.getByText(/Found on Factory’s trusted PATH .*node/)).toBeVisible()
    await expect(missing).toHaveCount(0)
    await captureDesign(page, 'environment-recovered')
    await page.getByRole('button', { name: 'Verify preflight checks' }).click()
    await expect(page.getByLabel('Repository setup result')).toContainText('passed', {
      timeout: checkTimeout,
    })
  } finally {
    await stop()
  }
})
