import '../../support/select-fields'
import { answer as confirmAnswer } from '@/lib/confirm'
import { INLINE, named } from '../../support/overlay'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, expect, test } from 'vitest'
import { answer, stubFetch } from '../../support/board'
import PluginSkills from '@/components/PluginSkills.vue'
import TicketSkills from '@/components/ticket/TicketSkills.vue'

enableAutoUnmount(afterEach)
function skillsPage() {
  return mount(PluginSkills, {
    attachTo: document.body,
    global: { stubs: { Teleport: { ...INLINE.Teleport, inheritAttrs: false } } },
  })
}
const revision = 'a'.repeat(40)
const path = 'plugins/ui/skills/contrast/SKILL.md'
const source = '/local/plugins'

test('review a skill, save the exact revision and switch projects', async () => {
  let connected = false
  let paths: string[] = []
  const sent = stubFetch((url, init) => {
    if (url.endsWith('/marketplaces')) {
      if (init?.method === 'POST') {
        connected = true
        return answer({})
      }
      return answer(
        connected
          ? [
              {
                name: 'team',
                source,
                revision,
                projects: paths.length
                  ? { web: { revision, paths, stages: { [path]: ['review'] } } }
                  : {},
              },
            ]
          : [],
      )
    }
    if (url.endsWith('/projects/web') && init?.method === 'POST') paths = [path]
    if (url.endsWith('/details'))
      return answer({
        [path]: { description: 'Check readability', dependencies: true },
        'skills/testing/SKILL.md': { blocked: true, description: 'Unavailable' },
      })
    if (url.endsWith('/catalog'))
      return answer({ revision, paths: [path, 'skills/testing/SKILL.md'] })
    if (url.endsWith('/preview')) return answer({ text: 'Check foreground color.' })
    if (url.endsWith('/plugin-skills')) return answer(['web', 'app'])
    if (init?.method === 'POST') return answer({ notice: 'Saved' })
    return answer({})
  })
  const page = skillsPage()
  await flushPromises()
  await named(page, 'Add marketplace').trigger('click')
  await page.get('#plugin-name').setValue('team')
  await page.get('#plugin-source').setValue(source)
  await page.get('form').trigger('submit')
  await flushPromises()
  expect(sent.some((call) => call.url.includes('/projects/'))).toBe(false)
  expect(page.text()).toContain('Check dependencies')
  const selected = page.findAll('button').find((b) => b.text().startsWith('Selected only'))
  if (!selected) throw new Error('Missing selection filter')
  await selected.trigger('click')
  expect(selected.attributes('aria-pressed')).toBe('true')
  expect(page.findAll('[role="checkbox"]')).toHaveLength(0)
  await selected.trigger('click')
  await page.get('input[type="search"]').setValue('no-such-skill')
  expect(page.get('[data-section-empty]').text()).toContain('No matching skills.')
  await page.get('input[type="search"]').setValue('readability')
  expect(page.find('[data-section-empty]').exists()).toBe(false)
  expect(page.findAll('[role="checkbox"]')).toHaveLength(1)
  await page.get('[aria-label^="Preview "]').trigger('click')
  await flushPromises()
  expect(page.get('pre').text()).toBe('Check foreground color.')
  await page.get('[role="checkbox"]').trigger('click')
  await page.get('[aria-label^="Stages for "] button:last-child').trigger('click')
  await page.get('[aria-labelledby="plugin-catalog"] [data-section-head] button').trigger('click')
  await flushPromises()
  expect(sent).toContainEqual({
    method: 'POST',
    url: '/api/plugin-skills/projects/web',
    body: { name: 'team', source, revision, paths: [path], stages: { [path]: ['review'] } },
  })
  await page.get('[aria-label=Repository]').setValue('app')
  await flushPromises()
  expect(page.text()).toContain('0 enabled')
  expect(sent.filter((call) => call.url.endsWith('/details'))).toHaveLength(1)
  expect(page.get('[role="checkbox"]').attributes('aria-checked')).toBe('false')
  await page.get('[aria-label="Copy selection from"]').setValue('web')
  await flushPromises()
  expect(page.get('[role="checkbox"]').attributes('aria-checked')).toBe('true')
  expect(sent.some((call) => call.url.endsWith('/projects/app'))).toBe(false)
  expect(
    sent.filter((call) => call.url.endsWith('/marketplaces') && call.method === 'POST'),
  ).toHaveLength(1)
})

test('ticket picker overrides defaults with an empty selection', async () => {
  const sent = stubFetch(() => answer({ available: ['team:' + path], selected: null }))
  const page = mount(TicketSkills, {
    props: { base: '/api/tickets/web/CF-1' },
    global: { stubs: { RouterLink: true } },
  })
  await page.get('button[aria-expanded]').trigger('click')
  await flushPromises()
  await page.get('[role="checkbox"]').trigger('click')
  await page.get('[role="checkbox"][aria-checked="true"]').trigger('click')
  await page.get('button:not([role]):not([aria-expanded])').trigger('click')
  await flushPromises()
  expect(sent.at(-1)?.body).toEqual({ selected: [] })
})

async function browseInstalled() {
  const next = 'b'.repeat(40)
  const sent = stubFetch((url, init) => {
    if (url.endsWith('/plugin-skills')) return answer(['app', 'web'])
    if (url.endsWith('/details'))
      return answer({
        [path]: { description: 'Check readability', dependencies: true },
        'skills/testing/SKILL.md': { blocked: true, description: 'Unavailable' },
      })
    if (url.endsWith('/catalog'))
      return answer({ revision: next, paths: [path, 'skills/test/SKILL.md'] })
    if (init?.method) return answer({})
    return answer([
      { name: 'team', source, revision, projects: { web: { revision, paths: [path] } } },
    ])
  })
  const page = skillsPage()
  await flushPromises()
  const click = async (label: string) => {
    const button = page.findAll('button').find((b) => b.text() === label)
    if (!button) throw Error(label)
    await button.trigger('click')
  }
  expect(page.text()).toContain('team')
  await click('Browse skills')
  await flushPromises()
  expect(sent.filter((call) => call.url.endsWith('/catalog')).at(-1)?.body).toEqual({
    source,
    revision,
  })
  await click('Check updates')
  await flushPromises()
  expect(sent.filter((call) => call.url.endsWith('/catalog')).at(-1)?.body).toEqual({
    source,
    revision: 'HEAD',
  })
  await page.get('[aria-label=Plugin]').setValue('plugins/ui')
  expect(page.findAll('[role=checkbox]')).toHaveLength(1)
  return { page, click, next, sent }
}

test('reuse an installed checkout and protect unsaved choices', async () => {
  const { page } = await browseInstalled()
  await page.get('[role=checkbox]').trigger('click')
  await page.get('[aria-label=Repository]').setValue('app')
  confirmAnswer(false)
  await flushPromises()
  expect(page.text()).toContain('Save 0 for web')
})

test('review changes before replacing or removing a pinned source', async () => {
  const { click, sent, next } = await browseInstalled()
  await click('Save 1 for web')
  confirmAnswer(true)
  await flushPromises()
  expect(sent).toContainEqual({
    method: 'POST',
    url: '/api/plugin-skills/projects/web',
    body: { source, revision: next, name: 'team', paths: [path] },
  })
  await click('Disable for web')
  confirmAnswer(true)
  await flushPromises()
  expect(sent.some((call) => call.method === 'DELETE' && call.url.endsWith('/web/team'))).toBe(true)
})

test('retry restores the marketplace form after a read failure', async () => {
  let offline = true
  stubFetch(() => (offline ? answer({ detail: 'Marketplace offline' }, 503) : answer([])))
  const page = skillsPage()
  await flushPromises()
  expect(page.get('[role=alert]').text()).toContain('Marketplace offline')
  offline = false
  await page.get('[role=alert] button').trigger('click')
  await flushPromises()
  expect(page.find('[role=alert]').exists()).toBe(false)
  expect(page.find('#plugin-name').exists()).toBe(false)
  await named(page, 'Add marketplace').trigger('click')
  expect(page.get('[role=dialog]').find('#plugin-name').exists()).toBe(true)
  page.unmount()
})
