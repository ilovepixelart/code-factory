import { computed, onMounted, ref } from 'vue'
import { act, ask, post } from '@/lib/actions'
import { confirm } from '@/lib/confirm'
import { refusalText } from '@/lib/notice'

import { picker, type Catalog } from './pluginPicker'
interface Market {
  name: string
  source: string
  revision: string
  projects: Record<string, Catalog>
}
const api = '/api/plugin-skills'
const registry = api + '/marketplaces'
function requestState() {
  const busy = ref(false)
  const error = ref('')
  const message = ref('')
  async function run(work: () => Promise<void>) {
    if (busy.value) return
    busy.value = true
    error.value = message.value = ''
    try {
      await work()
    } catch (e) {
      error.value = refusalText(e)
    } finally {
      busy.value = false
    }
  }
  return { busy, error, message, run }
}
function skillState() {
  const fields = picker()
  const { catalog, selected } = fields
  const markets = ref<Market[]>([])
  const projects = ref<string[]>([])
  const project = ref('')
  const active = ref<Market>()
  const adding = ref(false)
  const name = ref('')
  const source = ref('')
  const revision = ref('')
  const { busy, error, message, run } = requestState()
  const endpoint = computed(() => api + '/projects/' + encodeURIComponent(project.value))
  const installed = computed(() =>
    active.value && Object.hasOwn(active.value.projects, project.value)
      ? active.value.projects[project.value]
      : undefined,
  )
  const conflict = computed(() =>
    markets.value.some(
      (m) =>
        m.name === active.value?.name &&
        m.source !== active.value.source &&
        Object.hasOwn(m.projects, project.value),
    ),
  )
  const missing = computed(
    () => installed.value?.paths.filter((p) => !catalog.value?.paths.includes(p)) ?? [],
  )
  const dirty = computed(
    () =>
      !!catalog.value &&
      (selected.value.length !== (installed.value?.paths.length ?? 0) ||
        selected.value.some(
          (p) =>
            !installed.value?.paths.includes(p) ||
            (fields.stages.value[p] ?? []).join() !== (installed.value.stages?.[p] ?? []).join(),
        )),
  )
  async function refresh() {
    markets.value = await ask<Market[]>(registry)
    adding.value = !markets.value.length
  }
  function start() {
    void run(async () => {
      projects.value = await ask<string[]>(api)
      await refresh()
      project.value = Object.keys(markets.value[0]?.projects ?? {})[0] ?? projects.value[0] ?? ''
    })
  }
  onMounted(start)
  return {
    ...fields,
    markets,
    projects,
    project,
    active,
    adding,
    name,
    source,
    revision,
    busy,
    error,
    message,
    installed,
    missing,
    conflict,
    dirty,
    start,
    endpoint,
    run,
    refresh,
  }
}

type State = ReturnType<typeof skillState>

function browsing(state: State) {
  const {
    clear,
    adding,
    active,
    installed,
    catalog,
    selected,
    message,
    dirty,
    project,
    run,
    preview,
  } = state
  async function open(item: Market, latest = false) {
    clear()
    adding.value = false
    active.value = item
    const pin = installed.value
    const result = await post<Catalog>(api + '/catalog', {
      source: item.source,
      revision: latest ? 'HEAD' : (pin?.revision ?? item.revision),
    })
    await state.describe(item.source, result)
    state.stages.value = { ...pin?.stages }
    catalog.value = result
    selected.value = pin?.paths.filter((p) => result.paths.includes(p)) ?? []
    if (pin)
      message.value =
        pin.revision === result.revision
          ? 'Viewing the installed revision.'
          : 'Different revision available. Review changes before saving.'
  }
  async function discard() {
    return (
      !dirty.value ||
      (await confirm('Discard unsaved skill selections for ' + project.value + '?', {
        title: 'Unsaved changes',
        verb: 'Discard',
      }))
    )
  }
  function browse(item: Market, latest = false) {
    void run(async () => {
      if (await discard()) await open(item, latest)
    })
  }
  function changeProject(value: string) {
    void run(async () => {
      if (!(await discard())) return
      project.value = value
      if (active.value) await open(active.value)
    })
  }
  function inspect(path: string) {
    void run(async () => {
      if (!active.value || !catalog.value) return
      preview.value = undefined
      const { text } = await post<{ text: string }>(api + '/preview', {
        source: active.value.source,
        revision: catalog.value.revision,
        path,
      })
      preview.value = { path, text }
    })
  }
  return { open, discard, browse, changeProject, inspect }
}
function selection(fields: State) {
  const {
    refresh,
    active,
    markets,
    clear,
    run,
    catalog,
    project,
    conflict,
    selected,
    installed,
    endpoint,
    message,
  } = fields
  async function reload(item: Market) {
    await refresh()
    active.value = markets.value.find((m) => m.name === item.name && m.source === item.source)
    if (!active.value) clear()
  }
  function save() {
    void run(async () => {
      const item = active.value
      if (!item || !catalog.value || !project.value || conflict.value || !selected.value.length)
        return
      if (
        installed.value &&
        !(await confirm(
          `Replace the enabled skills and pinned revision for ${item.name} in ${project.value}?`,
          { title: 'Update skills', verb: 'Update' },
        ))
      )
        return
      const stages = fields.stageChoices()
      await act('POST', endpoint.value, {
        ...(Object.keys(stages).length ? { stages } : {}),
        source: item.source,
        revision: catalog.value.revision,
        name: item.name,
        paths: selected.value,
      })
      await reload(item)
      message.value =
        'Saved ' + String(selected.value.length) + ' skills for ' + project.value + '.'
    })
  }
  function remove(item: Market, disconnect = false) {
    void run(async () => {
      const label = disconnect ? 'Disconnect' : 'Disable'
      if (
        !(await confirm(
          disconnect
            ? 'Forget ' + item.name + ' in this workspace?'
            : 'Disable all ' + item.name + ' skills in ' + project.value + '?',
          { title: label + ' marketplace', verb: label },
        ))
      )
        return
      await act(
        'DELETE',
        (disconnect ? registry : endpoint.value) + '/' + encodeURIComponent(item.name),
      )
      if (disconnect) {
        await refresh()
        if (active.value?.name === item.name) {
          clear()
          active.value = undefined
        }
      } else {
        await reload(item)
        selected.value = []
        fields.onlySelected.value = false
      }
      message.value = disconnect
        ? 'Marketplace disconnected.'
        : 'Skills disabled for ' + project.value + '.'
    })
  }
  return { save, remove }
}
export function usePluginSkills() {
  const state = skillState()
  const { name, source, revision, markets, run, refresh, message } = state
  const { open, discard, ...actions } = browsing(state)
  function connect() {
    void run(async () => {
      if (!(await discard())) return
      await act('POST', registry, {
        name: name.value,
        source: source.value,
        revision: revision.value || 'HEAD',
      })
      await refresh()
      const item = markets.value.find((m) => m.name === name.value && m.source === source.value)
      name.value = source.value = revision.value = ''
      if (item) await open(item)
      message.value = 'Marketplace connected. Choose skills to enable for a repository.'
    })
  }
  function copyFrom(repo: string) {
    void run(async () => {
      const origin = state.active.value?.projects[repo]
      const target = state.catalog.value
      if (!origin || !target || !(await discard())) return
      state.stages.value = { ...origin.stages }
      state.selected.value = origin.paths.filter(
        (path) => target.paths.includes(path) && !state.details.value[path]?.blocked,
      )
      const skipped = origin.paths.length - state.selected.value.length
      message.value = `Copied ${String(state.selected.value.length)} choices from ${repo}. ${String(skipped)} unavailable. Review before saving.`
    })
  }
  return { ...state, ...actions, ...selection(state), connect, copyFrom }
}
