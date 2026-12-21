import type { Locator } from '@playwright/test'
export async function choose(trigger: Locator, choice: string | { label: string }) {
  await trigger.click()
  const options = trigger.page().getByRole('listbox')
  if (typeof choice === 'string')
    await options.locator(`[role="option"][data-value="${choice}"]`).click()
  else await options.getByRole('option', { name: choice.label, exact: true }).click()
}
