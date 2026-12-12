// Exercise the served board, PostgreSQL and real Git. Only the GitHub CLI is substituted.
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import type { Browser } from '@playwright/test'
import { tmpdir } from 'node:os'
import { delimiter, join } from 'node:path'
import {
  codeFactory,
  dropSample,
  expect,
  git,
  prepareSample,
  present,
  Served,
  start,
  test,
} from './fixtures'

const JOURNEY_TIMEOUT = 90_000

async function exerciseJourney(browser: Browser, interrupt: boolean) {
  test.setTimeout(JOURNEY_TIMEOUT)
  const schema = prepareSample('empty')
  const directory = mkdtempSync(join(tmpdir(), 'factory-journey-'))
  const repo = join(directory, 'journey')
  const origin = join(directory, 'origin.git')
  const env = {
    ...process.env,
    CODE_FACTORY_DB_SCHEMA: schema,
    CODE_FACTORY_STATE_DIR: join(directory, 'state'),
    PATH: [directory, process.env.PATH].join(delimiter),
  }
  let stop: (() => Promise<void>) | undefined
  try {
    mkdirSync(repo)
    git(directory, 'init', '--bare', '--initial-branch=main', origin)
    git(repo, 'init', '--initial-branch=main')
    mkdirSync(join(repo, '.code-factory'))
    writeFileSync(join(repo, '.code-factory/config.toml'), '[agents]\nship = false\n')
    git(repo, 'add', '.')
    git(repo, 'commit', '-m', 'Initial repository')
    git(repo, 'remote', 'add', 'origin', origin)
    git(repo, 'push', '-u', 'origin', 'main')
    git(repo, 'remote', 'set-head', 'origin', 'main')

    if (interrupt) {
      writeFileSync(join(directory, 'interrupt-create'), '')
      writeFileSync(join(directory, 'interrupt-merge'), '')
    }
    const gh = join(directory, 'gh')
    writeFileSync(
      gh,
      `#!/bin/sh
set -eu
url=https://github.com/example/journey/pull/1
state_dir=$(dirname "$0")
interrupt_once() {
  if test -f "$state_dir/interrupt-$1"; then
    rm "$state_dir/interrupt-$1"
    # This CLI is spawned directly by the isolated board.
    ps -p "$PPID" -o command= | grep -q 'code-factory serve' || exit 2
    kill -KILL "$PPID"
    exit 1
  fi
}
case "$1 $2" in
  'pr list') echo '[]' ;;
  'pr create')
    interrupt_once create
    echo created >> "$state_dir/creates"
    echo "$url" ;;
  'pr view')
    head=$(git rev-parse refs/remotes/origin/ticket/cf-1)
    state=OPEN
    if test -f "$state_dir/merges"; then state=MERGED; fi
    printf '{"url":"%s","number":1,"headRefOid":"%s","baseRefName":"main","state":"%s","mergeStateStatus":"CLEAN","isDraft":false,"statusCheckRollup":[]}\\n' "$url" "$head" "$state" ;;
  'pr merge')
    test "$3" = "$url" && test "$4" = --merge && test "$5" = --match-head-commit
    test "$6" = "$(git rev-parse refs/remotes/origin/ticket/cf-1)"
    git push origin "$6:refs/heads/main"
    echo merged >> "$state_dir/merges"
    interrupt_once merge ;;
  *) exit 1 ;;
esac
`,
    )
    chmodSync(gh, 0o700)
    codeFactory(['track', repo], env)
    codeFactory(['halt'], env)
    let server = await start(schema, { env })
    stop = server.stop
    let served = new Served(server.url, schema)
    const page = await browser.newPage()
    await page.goto(server.url + '/tickets')
    const repos = Promise.withResolvers<boolean>()
    await page.route(
      '**/api/repositories',
      async (route) => {
        await repos.promise
        await route.continue()
      },
      { times: 1 },
    )
    await page.keyboard.press('n')
    const dialog = page.getByRole('dialog', { name: 'New ticket' })
    const created = page.waitForResponse(
      (r) => r.url().endsWith('/api/tickets') && r.request().method() === 'POST',
    )
    await dialog.getByRole('textbox', { name: 'Title', exact: true }).fill('Deliver a release note')
    const create = dialog.getByRole('button', { name: 'Create ticket' })
    try {
      await expect(create).toBeDisabled()
    } finally {
      repos.resolve(true)
    }
    await create.click()
    expect((await created).status()).toBe(201)
    const card = (column: string) =>
      page
        .getByRole('region', { name: column, exact: true })
        .getByRole('link', { name: 'Deliver a release note' })
    await expect(card('Spec')).toBeVisible()
    const tree = present(
      codeFactory(['start', 'CF-1', '--repository', repo], env).trim().split(' on ')[0],
      'Factory worktree path',
    )
    writeFileSync(join(tree, 'release.txt'), 'Ready to ship\n')
    git(tree, 'add', 'release.txt')
    git(tree, 'commit', '-m', 'Write release note')
    const head = git(tree, 'rev-parse', 'HEAD')
    await page.reload()
    await expect(card('Build')).toBeVisible()
    const path = '/api/tickets/journey/CF-1'
    async function restartDuring(action: string, body = {}) {
      const request = served.api('POST', path + action, body)
      await expect(request).rejects.toThrow()
      await expect
        .poll(() => server.server.exitCode !== null || server.server.signalCode !== null)
        .toBe(true)
      await server.stop()
      server = await start(schema, { env })
      stop = server.stop
      served = new Served(server.url, schema)
      await page.goto(server.url + '/tickets')
    }
    if (interrupt) await restartDuring('/ship')
    const ship = await served.api('POST', path + '/ship')
    expect(ship, JSON.stringify(ship.json)).toMatchObject({ status: 200 })
    await page.reload()
    await expect(card('Review')).toBeVisible()
    if (interrupt) await restartDuring('/merge', { expected_head: head })
    const merge = await served.api('POST', path + '/merge', { expected_head: head })
    expect(merge, JSON.stringify(merge.json)).toMatchObject({ status: 200 })
    await page.reload()
    await expect(card('Merged')).toBeVisible()
    expect(git(origin, 'rev-parse', 'main')).toBe(head)
    await page.close()
    return {
      creates: readFileSync(join(directory, 'creates'), 'utf8').trim().split('\n'),
      merges: readFileSync(join(directory, 'merges'), 'utf8').trim().split('\n'),
    }
  } finally {
    await stop?.()
    dropSample(schema)
    rmSync(directory, { recursive: true, force: true })
  }
}

test('a ticket reaches Merged on the exact commit shipped from Build', async ({ browser }) => {
  expect(await exerciseJourney(browser, false)).toStrictEqual({
    creates: ['created'],
    merges: ['merged'],
  })
})

test('retrying interrupted delivery creates one PR and merges the shipped commit once', async ({
  browser,
}) => {
  expect(await exerciseJourney(browser, true)).toStrictEqual({
    creates: ['created'],
    merges: ['merged'],
  })
})
