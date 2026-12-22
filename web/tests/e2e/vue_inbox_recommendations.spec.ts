// Only the disposable board shell is real. All questions and answers are local fixtures.
import { box, captureDesign, expect, test, useTheme } from './fixtures'

const questions = Array.from({ length: 12 }, (_, i) => ({
  ticket: { repository: 'sample', id: 'CF-' + String(i + 1), title: 'Checkout' },
  since: 1790000000,
  question: {
    id: i + 1,
    document: 'spec',
    index: 0,
    text:
      i === 0
        ? 'How long should we keep a saved basket?'
        : 'Which fallback should we use for step ' + String(i + 1) + '?',
    several: false,
    choices: [
      {
        text: i === 0 ? 'Thirty days' : 'Keep the current setting',
        recommended: true,
        reason: '',
        ticked: false,
      },
      { text: 'Review manually', recommended: false, reason: '', ticked: false },
    ],
  },
}))

test('reviewing many recommended answers keeps both actions visible and Back sends nothing', async ({
  page,
  api,
}) => {
  const inbox = await api.api('GET', '/api/inbox')
  expect(inbox.status).toBe(200)
  await page.route('**/api/inbox', (route) =>
    route.fulfill({
      json: { ...(inbox.json as object), questions, count: questions.length },
    }),
  )
  const writes: string[] = []
  await page.route('**/api/tickets/**/answers', (route) => {
    writes.push(route.request().method())
    return route.fulfill({ status: 409, json: { detail: 'No answers expected' } })
  })
  await page.setViewportSize({ width: 360, height: 540 })
  await page.goto(api.url + '/inbox')
  await useTheme(page, 'dark')
  const open = page.getByRole('button', { name: 'Accept 12 recommended' })
  await open.click()
  const dialog = page.getByRole('alertdialog', { name: 'Send 12 recommended answers' })
  const cancel = dialog.getByRole('button', { name: 'Cancel' })
  const send = dialog.getByRole('button', { name: 'Send 12 answers' })
  await expect(cancel).toBeFocused()
  await expect(send).toBeInViewport({ ratio: 1 })
  const list = dialog.getByRole('region', { name: 'Answers to review' })
  await expect(list.getByText('Thirty days')).toBeInViewport()
  await captureDesign(page, 'inbox-batch-mobile')
  await page.keyboard.press('Shift+Tab')
  await expect(list).toBeFocused()
  await page.keyboard.press('End')
  await expect(
    list.getByText('Which fallback should we use for step 12?', { exact: false }),
  ).toBeInViewport()
  await page.keyboard.press('Home')
  await expect(list.getByText('Thirty days')).toBeInViewport()
  await page.keyboard.press('Tab')
  await expect(cancel).toBeFocused()
  expect(await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)
  expect((await box(cancel)).x).toBeLessThan((await box(send)).x)
  await page.goBack()
  await expect(dialog).toHaveCount(0)
  await expect(page).toHaveURL(api.url + '/inbox')
  await expect(open).toBeFocused()
  await page.setViewportSize({ width: 1024, height: 660 })
  await useTheme(page, 'light')
  await open.click()
  await expect(cancel).toBeFocused()
  await captureDesign(page, 'inbox-batch')
  await cancel.click()
  await expect(open).toBeFocused()
  expect(writes).toStrictEqual([])
})
