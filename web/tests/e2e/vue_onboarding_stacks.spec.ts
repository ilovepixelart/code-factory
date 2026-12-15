import { existsSync, readFileSync } from 'node:fs'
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
      expect(readFileSync(config, 'utf8')).toContain(`main = "${command}"`)
    } finally {
      await stop()
    }
  })
}
