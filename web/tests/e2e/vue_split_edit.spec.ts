// CF-250: split agents now file children directly. Review a child through its Inbox question.
import { expect, seedInbox, test, type Served } from './fixtures'

async function child(served: Served, title: string, blockedBy: string[] = []): Promise<string> {
  const result = await served.api('POST', '/api/tickets', {
    repository: 'sample',
    title,
    parent: 'CF-2',
    blocked_by: blockedBy,
  })
  expect(result.status, JSON.stringify(result.json)).toBe(201)
  return (result.json as { id: string }).id
}

test('e2e_a_proposed_ticket_is_edited_from_the_inbox', async ({ served, page }) => {
  const first = await child(served, 'Import the brief')
  const second = await child(served, 'Show the import', [first])
  seedInbox(served, {
    ticket: second,
    question: { text: 'Accept the split?', choices: [{ text: 'Accept' }, { text: 'Decline' }] },
  })
  await page.goto(`${served.url}/inbox`)
  const questions = page.getByRole('region', { name: 'Questions' })
  await questions.getByRole('link', { name: /Show the import/ }).click()
  const title = page.getByRole('textbox', { name: 'Title', exact: true })
  await expect(title).toHaveValue('Show the import')
  await title.fill('Draft the requirements')
  await title.press('Enter')
  await expect
    .poll(() => served.fields(second))
    .toMatchObject({ title: 'Draft the requirements', parent: 'CF-2', blocked_by: first })
  await page.goto(`${served.url}/inbox`)
  await expect(questions).toContainText('Draft the requirements')
  await questions.getByRole('radio', { name: 'Accept' }).check()
  await questions.getByRole('button', { name: 'Answer' }).click()
  await expect(questions).toBeHidden()
  const ticket = await served.api('GET', `/api/tickets/sample/${second}`)
  expect(ticket.json).toMatchObject({ questions: [{ answer: 'Accept' }] })
})
