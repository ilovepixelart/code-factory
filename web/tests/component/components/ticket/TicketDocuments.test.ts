import { afterEach, describe, expect, test, vi } from 'vitest'
import { present } from '../../../support/present'
import { form, view } from '../../../support/ticketForm'

afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('the documents', () => {
  const documented = {
    ...(view as object),
    documents: [
      { stage: 'requirements', html: '<p>The problem.</p>' },
      { stage: 'mock', html: '<p>The board.</p>', files: ['board.png', 'notes.html'] },
      { stage: 'spec', html: '<p>The design.</p>' },
      { stage: 'uat', html: null },
    ],
  }

  test('requirements constrain wide document content and wrap tab headings', async () => {
    const { page } = await form(documented)
    const docs = page.get('[aria-labelledby="documents-heading"]')
    expect(docs.get('[role="tablist"]').classes()).toContain('flex-wrap')
    expect(docs.get('.typeset-doc').classes()).toContain('overflow-x-auto')
    page.unmount()
  })

  test('a check name can break at underscores without changing the text or flattening markup', async () => {
    const name = 'test_checkout_does_not_charge_twice'
    const html = `<table><tbody><tr><td>R1</td><td>${name}</td><td><code>${name}</code></td>
      <td><strong>keep_this</strong></td><td>A sentence with_a_word</td><td><a href="/guide">read_more</a></td></tr></tbody></table>`
    const { page } = await form({ ...documented, documents: [{ stage: 'requirements', html }] })
    const cells = page.get('[data-ticket-document]').findAll('td')
    expect(cells.map((cell) => cell.text())).toEqual([
      'R1',
      name,
      name,
      'keep_this',
      'A sentence with_a_word',
      'read_more',
    ])
    expect(cells.map((cell) => cell.findAll('wbr').length)).toEqual([0, 5, 5, 0, 0, 0])
    expect(page.get('td code').element.textContent).toBe(name)
    expect(page.get('td a').attributes('href')).toBe('/guide')
    page.unmount()
  })

  // CF-835-R3: the Mock tab shows mock.md, then each image under mock/ drawn from the board's route
  // and each other file by its name.
  test('the_mock_tab_shows_its_drawing_and_files', async () => {
    const { page } = await form(documented)
    const tab = present(
      page.findAll('[role="tab"]').find((t) => t.text() === 'Mock'),
      'the Mock tab',
    )
    await tab.trigger('mousedown', { button: 0 })

    const panel = present(
      page.findAll('[role="tabpanel"]').find((p) => p.text().includes('The board.')),
      'the mock panel',
    )
    const images = panel.findAll('img').map((i) => [i.attributes('src'), i.attributes('alt')])

    expect(images).toEqual([['/api/tickets/sample/CF-1/mock/board.png', 'board.png']])
    expect(panel.text()).toContain('notes.html')
  })

  // CF-1206: only the documents written get a tab; none reads "(missing)".
  test('only_written_documents_get_a_tab', async () => {
    const { page } = await form(documented)

    const labels = page.findAll('[role="tab"]').map((t) => t.text())

    expect(labels.filter((l) => /Requirements|Mock|Spec|UAT/.test(l))).toEqual([
      'Requirements',
      'Mock',
      'Spec',
    ])
    expect(page.text()).not.toContain('missing')
  })

  // CF-1206: keep guidance separate from the tabs for documents that have content.
  test('a_missing_document_is_offered_to_add', async () => {
    const { page } = await form(documented)

    const add = page.find('[aria-label="How to add documents"]')

    expect(add.text()).toContain('UAT')
    expect(add.text()).toContain('write_document')
    expect(add.text()).toContain('CF-1')
    expect(add.text()).toContain('uat')
    expect(add.text()).not.toContain('.code-factory/tickets/')
    expect(add.get('button').attributes('type')).toBe('button')
    expect(add.text()).not.toContain('Spec')
  })

  // CF-1206: with every document written there is nothing to add.
  test('no_add_a_document_when_all_are_written', async () => {
    const all = {
      ...(view as object),
      documents: [{ stage: 'spec', html: '<p>The design.</p>' }],
    }
    const { page } = await form(all)

    expect(page.find('[aria-label="How to add documents"]').exists()).toBe(false)
  })
})
