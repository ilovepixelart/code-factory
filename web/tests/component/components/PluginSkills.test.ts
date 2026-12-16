import { flushPromises, mount } from '@vue/test-utils'
import { expect, test } from 'vitest'
import { answer as confirmAnswer } from '@/lib/confirm'
import { answer, stubFetch } from '../../support/board'
import PluginSkills from '@/components/PluginSkills.vue'
import TicketSkills from '@/components/ticket/TicketSkills.vue'

const revision = 'a'.repeat(40)
const path = 'plugins/ui/skills/contrast/SKILL.md'
const source = '/local/plugins'

test('review a skill, save the exact revision and switch projects', async () => {
  const sent = stubFetch((url, init) => {
    if (url.endsWith('/catalog'))
      return answer({ revision, paths: [path, 'skills/testing/SKILL.md'] })
    if (url.endsWith('/preview')) return answer({ text: 'Check foreground color.' })
    if (url.endsWith('/plugin-skills')) return answer(['web', 'app'])
    if (init?.method === 'POST') return answer({ notice: 'Saved' })
    return answer({})
  })
  const page = mount(PluginSkills)
  await flushPromises()
  await page.get('#plugin-name').setValue('team')
  await page.get('#plugin-source').setValue(source)
  await page.get('form').trigger('submit')
  await flushPromises()
  await page.get('input[type="search"]').setValue('unmatched')
  expect(page.text()).toContain('No matching skills.')
  await page.get('input[type="search"]').setValue('contrast')
  expect(page.findAll('[role="checkbox"]')).toHaveLength(1)
  await page.get('[aria-label^="Preview "]').trigger('click')
  await flushPromises()
  expect(page.get('pre').text()).toBe('Check foreground color.')
  await page.get('[role="checkbox"]').trigger('click')
  await page.get('[aria-labelledby="plugin-catalog"] [data-section-head] button').trigger('click')
  await flushPromises()
  expect(sent).toContainEqual({
    method: 'POST',
    url: '/api/plugin-skills/projects/web',
    body: { name: 'team', source, revision, paths: [path] },
  })
  await page.get('select').setValue('app')
  await flushPromises()
  expect(sent.at(-1)?.url).toBe('/api/plugin-skills/projects/app')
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

test('review changes before replacing or removing a pinned source', async () => {
  const next = 'b'.repeat(40)
  const sent = stubFetch((url, init) => {
    if (url.endsWith('/plugin-skills')) return answer(['web'])
    if (url.endsWith('/catalog')) return answer({ revision: next, paths: [path] })
    if (init?.method) return answer({})
    return answer({ team: { source, revision, paths: [path] } })
  })
  const page = mount(PluginSkills)
  await flushPromises()
  const button = (name: string) => page.findAll('button').find((b) => b.text() === name)
  await button('Manage')?.trigger('click')
  await flushPromises()
  expect(sent.at(-1)?.body).toEqual({ source, revision })
  await page.get('#plugin-revision').setValue('HEAD')
  expect(page.find('#plugin-catalog').exists()).toBe(false)
  await button('Clear')?.trigger('click')
  expect(page.find('#plugin-connect').text()).toContain('Connect a plugin repository')
  await button('Check updates')?.trigger('click')
  await flushPromises()
  expect(page.text()).toContain('Different revision')
  await button('Save selection (1)')?.trigger('click')
  confirmAnswer(true)
  await flushPromises()
  expect(sent).toContainEqual({
    method: 'POST',
    url: '/api/plugin-skills/projects/web',
    body: { source, revision: next, name: 'team', paths: [path] },
  })
  await button('Remove')?.trigger('click')
  confirmAnswer(true)
  await flushPromises()
  expect(sent).toContainEqual({
    method: 'DELETE',
    url: '/api/plugin-skills/projects/web/team',
    body: undefined,
  })
})
