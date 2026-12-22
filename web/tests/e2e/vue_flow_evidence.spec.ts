// A report large enough to exercise the two branch views and two distinct merge cohorts.
// Other reads use the served sample. Only the Flow report has a fixed response here.
import { flows } from '../../src/generated/answers'
import { captureDesign, expect, header, test, useTheme } from './fixtures'

function report() {
  const range = flows.find((entry) => entry.range === '30d')
  const base = range?.merged[0]
  if (!base) throw new Error('Expected a 30-day Flow sample')
  const branch = { repository: 'sample', stage: 'build', needs: '' }
  return {
    ...range,
    in_flight: 3,
    stuck: [
      {
        ...branch,
        id: 'CF-2',
        title: 'Resolve the failing check',
        age: 172800,
        needs: 'Check logs',
      },
    ],
    other_in_flight: [
      { ...branch, id: 'CF-1', title: 'Fresh branch', age: 600 },
      { ...branch, id: 'CF-3', title: 'Branch without a date', age: null },
    ],
    unknown_branch_ages: 1,
    autonomy: { autonomous: 0, assisted: 1, unknown: 1, share: 0 },
    merged: [
      { ...base, title: 'First pass' },
      {
        ...base,
        ticket: 'CF-51',
        branch: 'ticket/cf-51',
        title: 'Assisted revert',
        pull: 8,
        autonomy: 'assisted',
        reverted: true,
      },
    ],
  }
}

for (const [width, height, theme] of [
  [1024, 660, 'light'],
  [320, 640, 'dark'],
] as const) {
  test(`Flow figures open and focus the evidence in place at ${String(width)} px`, async ({
    api,
    page,
  }) => {
    await page.setViewportSize({ width, height })
    // Connect before selecting this range. The socket's initial reconciliation refreshes
    // queries that were already mounted, independently of any clicks on the report.
    await page.goto(`${api.url}/analytics`)
    await expect(header(page).getByText('live', { exact: true })).toBeVisible()
    let reads = 0
    await page.route('**/api/flow?range=30d', async (route) => {
      reads++
      await route.fulfill({ json: report() })
    })
    await page.getByRole('tab', { name: '30 days' }).click()
    const stuck = page.getByRole('heading', { name: /^Stuck/ })
    await expect(page.getByRole('link', { name: 'View in flight (3)' })).toBeVisible()
    await expect(stuck).toBeInViewport()
    await useTheme(page, theme)
    await captureDesign(page, `flow-stuck-${theme}`)
    const flight = page.getByRole('group', { name: 'In flight' })
    await flight.getByText('3', { exact: true }).click()
    const list = page.getByRole('region', { name: /^In flight/ })
    await expect(list.getByRole('heading')).toBeFocused()
    await expect(list.getByRole('heading')).toBeInViewport()
    await expect(list.getByRole('row')).toHaveCount(width < 768 ? 3 : 4)
    await expect(list).toContainText('Unknown branch age for 1 of 3 tickets')
    await expect(list.getByRole('link', { name: /Fresh branch/ })).toHaveAttribute(
      'href',
      '/tickets/sample/CF-1',
    )
    await expect(page).toHaveURL(/\/analytics\?range=30d&work=flight$/)
    await captureDesign(page, `flow-flight-${theme}`)
    await list.getByRole('link', { name: 'Show stuck only' }).press('Enter')
    await expect(stuck).toBeFocused()
    await expect(page).toHaveURL(/\/analytics\?range=30d$/)
    await page.getByRole('link', { name: 'Human intervention' }).press('Enter')
    const merged = page.getByRole('region', { name: /^Recently merged/ })
    await expect(merged.getByRole('heading')).toBeFocused()
    await expect(merged.getByRole('heading')).toBeInViewport()
    await expect(merged).toContainText('Assisted revert')
    await expect(merged.getByRole('row')).toHaveCount(width < 768 ? 1 : 2)
    await page.getByRole('link', { name: 'Merges that held' }).click()
    await expect(merged).toContainText('First pass')
    await expect(merged.getByRole('row')).toHaveCount(width < 768 ? 1 : 2)
    await page.getByRole('link', { name: /^Shipped/ }).click()
    await expect(merged.getByRole('row')).toHaveCount(width < 768 ? 2 : 3)
    await expect(page).toHaveURL(/\/analytics\?range=30d$/)
    const overflow = await page
      .getByRole('main')
      .evaluate((element) => element.scrollWidth - element.clientWidth)
    expect(overflow).toBe(0)
    expect(reads).toBe(1)
  })
}
