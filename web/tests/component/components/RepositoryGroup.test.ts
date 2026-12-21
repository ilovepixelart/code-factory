import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import RepositoryGroup from '@/components/RepositoryGroup.vue'
import { answer as confirm, question } from '@/lib/confirm'
import { answer, stubFetch } from '../../support/board'

const key = 'factory.projectGroups'
const saved = { name: 'Web & API', repos: ['web', 'api'] }
function form() {
  return mount(RepositoryGroup, {
    props: {
      primary: 'api',
      repositories: ['web', 'api', 'docs'],
      modelValue: ['docs'],
      coordination: { primary_first: false, scopes: { api: 'Keep API stable' } },
    },
  })
}
async function click(page: VueWrapper, label: string) {
  const button = page.findAll('button').find((item) => item.text() === label)
  if (!button) throw new Error('Missing button ' + label)
  await button.trigger('click')
  await flushPromises()
}
afterEach(() => {
  confirm(false)
  localStorage.removeItem(key)
  vi.unstubAllGlobals()
})

test('chooses an available group, switches the primary and keeps scopes with each repository', async () => {
  const sent = stubFetch(() => answer([saved, { name: 'Not tracked', repos: ['api', 'gone'] }]))
  const page = form()
  expect(sent).toHaveLength(0)
  await click(page, 'Saved repository groups')
  expect(page.text()).not.toContain('Not tracked')
  await page.get('[aria-label="Group name"]').setValue('  Web & API  ')
  await click(page, 'Save group')
  expect(sent).toHaveLength(1)
  await click(page, 'Web & API · Workspace')
  expect(page.emitted('update:modelValue')).toEqual([[['web']]])
  await page.setProps({ modelValue: ['web'] })
  await page.get('[aria-label="Scope for web"]').setValue('Update forms')
  expect(page.emitted('update:coordination')).toContainEqual([
    { primary_first: false, scopes: { api: 'Keep API stable', web: 'Update forms' } },
  ])
  await page.get('[aria-label="Primary first"]').trigger('click')
  expect(page.emitted('update:coordination')).toContainEqual([
    { primary_first: true, scopes: { api: 'Keep API stable', web: 'Update forms' } },
  ])
  await click(page, 'Make primary')
  expect(page.emitted('primary')).toEqual([['web']])
  expect(page.emitted('update:modelValue')?.at(-1)).toEqual([['api']])
  page.unmount()
})

test('cancelling a workspace deletion makes no request, accepting it removes only that name', async () => {
  const sent = stubFetch(() => answer([saved]))
  const page = form()
  await click(page, 'Saved repository groups')
  await click(page, 'Forget group')
  expect(question.text).toContain(saved.name)
  confirm(false)
  await flushPromises()
  expect(sent).toHaveLength(1)
  await click(page, 'Forget group')
  confirm(true)
  await flushPromises()
  expect(sent.map((r) => r.method)).toEqual(['GET', 'DELETE', 'GET'])
  expect(sent[1]?.url).toBe('/api/project-groups?name=Web%20%26%20API')
  page.unmount()
})

test('old browser groups can still be forgotten locally without a workspace deletion', async () => {
  localStorage.setItem(key, JSON.stringify([saved]))
  const sent = stubFetch(() => answer([]))
  const page = form()
  await click(page, 'Saved repository groups')
  expect(page.text()).toContain('Web & API · This browser')
  await click(page, 'Forget group')
  expect(localStorage.getItem(key)).toBe('[]')
  expect(page.text()).not.toContain('Web & API')
  expect(sent.map((r) => r.method)).toEqual(['GET', 'GET'])
  page.unmount()
})

test('list and save failures keep a draft group available for retry', async () => {
  const sent = stubFetch(() => {
    if (sent.length <= 2) return answer({ detail: 'Try later' }, 503)
    return answer([])
  })
  const page = form()
  await click(page, 'Saved repository groups')
  expect(page.text()).toContain('Try later')
  const name = page.get<HTMLInputElement>('[aria-label="Group name"]')
  await name.setValue('  Docs  ')
  await click(page, 'Save group')
  expect(name.element.value).toBe('  Docs  ')
  expect(page.text()).toContain('Try later')
  await click(page, 'Save group')
  expect(sent[2]).toEqual({
    method: 'POST',
    url: '/api/project-groups',
    body: { name: 'Docs', repos: ['api', 'docs'] },
  })
  expect(name.element.value).toBe('')
  expect(page.text()).not.toContain('Try later')
  page.unmount()
})

test('loading saved groups never claims they are empty or issues duplicate reads', async () => {
  let release!: (response: Response) => void
  const sent = stubFetch(
    () =>
      new Promise<Response>((resolve) => {
        release = resolve
      }),
  )
  const page = form()
  expect(page.find('[aria-label="Group name"]').exists()).toBe(false)
  await click(page, 'Saved repository groups')
  expect(page.text()).toContain('Loading saved groups')
  expect(page.text()).not.toContain('Choose multiple')
  await click(page, 'Saved repository groups')
  await click(page, 'Saved repository groups')
  expect(sent).toHaveLength(1)
  release(answer([saved]))
  await flushPromises()
  expect(page.text()).toContain('Web & API · Workspace')
  expect(page.text()).not.toContain('Loading saved groups')
  page.unmount()
})

test('a saved group survives a failed refresh and retry only reads', async () => {
  const docs = { name: 'Docs', repos: ['api', 'docs'] }
  const replies = [
    answer([]),
    answer({ notice: 'Saved' }),
    answer({ detail: 'Workspace is offline.' }, 503),
    answer([docs]),
  ]
  const sent = stubFetch(() => replies.shift() ?? answer({}, 500))
  const page = form()
  await click(page, 'Saved repository groups')
  const name = page.get<HTMLInputElement>('[aria-label="Group name"]')
  await name.setValue('Docs')
  const enter = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
  name.element.dispatchEvent(enter)
  await flushPromises()
  expect(enter.defaultPrevented).toBe(true)
  expect(name.element.value).toBe('')
  expect(page.text()).toContain('Saved group Docs.')
  expect(page.text()).toContain('Docs · Workspace')
  expect(page.text()).toContain('Workspace is offline.')
  await click(page, 'Read again')
  expect(sent.map((item) => item.method)).toEqual(['GET', 'POST', 'GET', 'GET'])
  expect(page.text()).not.toContain('Workspace is offline.')
  expect(page.text()).toContain('Docs · Workspace')
  page.unmount()
})

test('a slow save cannot be repeated and the next name stays in the field', async () => {
  let release!: (response: Response) => void
  const sent = stubFetch((_url, init) =>
    init?.method === 'POST'
      ? new Promise<Response>((resolve) => {
          release = resolve
        })
      : answer([]),
  )
  const page = form()
  await click(page, 'Saved repository groups')
  const name = page.get<HTMLInputElement>('[aria-label="Group name"]')
  await name.setValue('Docs')
  await click(page, 'Save group')
  await name.setValue('Next group')
  await name.trigger('keydown.enter')
  await click(page, 'Save group')
  release(answer({ notice: 'Saved' }))
  await flushPromises()
  expect(name.element.value).toBe('Next group')
  expect(sent.filter((item) => item.method === 'POST').map((item) => item.body)).toEqual([
    { name: 'Docs', repos: ['api', 'docs'] },
  ])
  page.unmount()
})

test('invalid storage or malformed server groups cannot break the ticket editor', async () => {
  localStorage.setItem(key, JSON.stringify([null, { name: 'broken' }, saved]))
  const sent = stubFetch(() => answer([{ name: 'bad', repos: [12] }]))
  const page = form()
  await click(page, 'Saved repository groups')
  expect(page.get('[role="alert"]').text()).toContain('invalid repository group')
  expect(page.text()).toContain('Web & API · This browser')
  await click(page, 'Web & API · This browser')
  expect(page.emitted('update:modelValue')).toEqual([[['web']]])
  expect(sent.map((item) => item.method)).toEqual(['GET'])
  page.unmount()
})
