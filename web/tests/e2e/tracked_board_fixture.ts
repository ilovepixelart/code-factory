import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { delimiter, join } from 'node:path'
import {
  Served,
  codeFactory,
  dropSample,
  git,
  prepareSample,
  start,
  test as boardTest,
} from './fixtures'

export const test = boardTest.extend<{
  tracked: Served
  trackedSample: string
  harnessScript: string
}>({
  harnessScript: ['#!/bin/sh\nexec sleep 120\n', { option: true }],
  trackedSample: ['board', { option: true }],
  tracked: async ({ trackedSample, harnessScript }, use) => {
    const directory = mkdtempSync(join(tmpdir(), 'factory-ticket-page-'))
    const schema = prepareSample(trackedSample)
    const repo = join(directory, 'sample')
    const env = {
      ...process.env,
      CODE_FACTORY_DB_SCHEMA: schema,
      CODE_FACTORY_STATE_DIR: join(directory, 'state'),
      PATH: [directory, process.env.PATH].join(delimiter),
    }
    let stop: (() => Promise<void>) | undefined
    try {
      mkdirSync(repo)
      git(repo, 'init', '--initial-branch=main')
      git(repo, 'commit', '--allow-empty', '-m', 'Initial repository')
      git(repo, 'switch', '-c', 'ticket/cf-2')
      writeFileSync(join(repo, 'change.txt'), 'The ticket changes this file.\n')
      git(repo, 'add', 'change.txt')
      git(repo, 'commit', '-m', 'Commit the ticket change')
      git(repo, 'switch', 'main')

      // Keep the split live until the UI observes its real run; no model account is used.
      writeFileSync(join(directory, 'claude'), harnessScript, { mode: 0o700 })
      codeFactory(['track', repo], env)
      const server = await start(schema, { env })
      stop = server.stop
      await use(new Served(server.url, schema))
    } finally {
      await stop?.()
      dropSample(schema)
      rmSync(directory, { recursive: true, force: true })
    }
  },
})
