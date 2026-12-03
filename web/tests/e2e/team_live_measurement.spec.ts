// Run this comparison explicitly so ordinary functional runs don't wait for twenty poll intervals.
import { expect, seedInbox, start, test } from './fixtures'

const MEASUREMENT_TIMEOUT = 240_000
// eslint-disable-next-line playwright/no-skipped-test -- the polling benchmark intentionally takes minutes
test.skip(process.env.CODE_FACTORY_MEASURE_LIVE !== '1', 'Opt-in local delivery benchmark')
for (const mode of ['polling', 'websocket']) {
  test(`local Inbox delivery with ${mode}`, async ({ page, served }) => {
    test.setTimeout(MEASUREMENT_TIMEOUT)
    const peer = await start(served.schema)
    try {
      // eslint-disable-next-line playwright/no-conditional-in-test -- the baseline disables socket delivery
      if (mode === 'polling') await page.routeWebSocket('**/api/live', (socket) => socket.close())
      for (let i = 0; i < 20; i++) {
        seedInbox(served, { ticket: 'CF-1', question: { text: `Timing sample ${String(i)}?` } })
      }
      await page.goto(peer.url + '/inbox')
      const { json } = await served.api('GET', '/api/tickets/sample/CF-1')
      const { questions } = json as {
        questions: { text: string; index: number; document: string }[]
      }
      const samples = questions.filter((question) => question.text.startsWith('Timing sample'))
      expect(samples).toHaveLength(20)
      let requests = 0
      const elapsed: number[] = []
      page.on('request', (request) => {
        if (new URL(request.url()).pathname.startsWith('/api/')) requests++
      })
      const started = performance.now()
      for (const q of samples) {
        const label = page.getByText(q.text, { exact: true })
        await label.waitFor()
        const before = performance.now()
        const reply = await served.api('POST', '/api/tickets/sample/CF-1/answers', {
          document: q.document,
          index: q.index,
          question: q.text,
          answer: 'Acknowledged',
        })
        expect(reply.status).toBe(200)
        await label.waitFor({ state: 'hidden' })
        elapsed.push(performance.now() - before)
      }
      const duration = performance.now() - started
      elapsed.sort((a, b) => a - b)
      console.log(
        JSON.stringify({
          mode,
          samples: elapsed.length,
          p95WriteToVisibleMs: elapsed[18],
          requestsPerTab: requests,
          durationMs: duration,
          requestsPerTabMinute: (requests * 60000) / duration,
        }),
      )
    } finally {
      peer.stop()
    }
  })
}
