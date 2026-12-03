import { setTimeout as delay } from 'node:timers/promises'
import { present } from '../support/present'
import { expect, seedInbox, start, test } from './fixtures'

const MEASUREMENT_TIMEOUT = 240_000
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
      const count = (await served.api('GET', '/api/inbox/count')).json as { count: number }
      const badge = page.getByRole('link', { name: `Inbox, ${String(count.count)} waiting` })
      await expect(badge).toBeVisible()
      const starts: number[] = []
      const latencies: number[] = []
      await page.exposeFunction('measureInboxCount', (value: number) => {
        const answered = count.count - value
        while (latencies.length < answered && latencies.length < starts.length) {
          latencies.push(performance.now() - present(starts[latencies.length], 'submission time'))
        }
      })
      await page.evaluate(() => {
        const observe = () => {
          const badge = document.getElementById('inbox-count')
          if (badge)
            void (
              window as unknown as Window & { measureInboxCount: (count: number) => Promise<void> }
            ).measureInboxCount(Number(badge.dataset.attention))
        }
        new MutationObserver(observe).observe(document.body, {
          childList: true,
          subtree: true,
          attributes: true,
          attributeFilter: ['data-attention'],
        })
      })
      let requests = 0
      page.on('request', (request) => {
        if (new URL(request.url()).pathname.startsWith('/api/')) requests++
      })
      const idleMs = 10000
      const intervalMs = 1000
      const activeMs = samples.length * intervalMs + 6000
      await delay(idleMs)
      const idleRequests = requests
      requests = 0
      const started = performance.now()
      for (const [index, q] of samples.entries()) {
        await delay(Math.max(0, started + index * intervalMs - performance.now()))
        starts.push(performance.now())
        const reply = await served.api('POST', '/api/tickets/sample/CF-1/answers', {
          document: q.document,
          index: q.index,
          question: q.text,
          answer: 'Acknowledged',
        })
        expect(reply.status).toBe(200)
      }
      await delay(Math.max(0, started + activeMs - performance.now()))
      expect(latencies).toHaveLength(samples.length)
      latencies.sort((a, b) => a - b)
      console.log(
        JSON.stringify({
          mode,
          samples: samples.length,
          idleMs,
          idleRequests,
          activeMs,
          intervalMs,
          activeRequests: requests,
          requestsPerChange: requests / samples.length,
          p95WriteToBadgeMs: latencies[Math.ceil(samples.length * 0.95) - 1],
        }),
      )
    } finally {
      peer.stop()
    }
  })
}
