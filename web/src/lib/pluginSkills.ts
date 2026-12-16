import { computed, onMounted, ref } from 'vue'
import { act, ask, post } from '@/lib/actions'
import { confirm } from '@/lib/confirm'
import { refusalText } from '@/lib/notice'
interface Catalog {
  revision: string
  paths: string[]
}
interface Source extends Catalog {
  source: string
}
const api = '/api/plugin-skills'
function skillState() {
  const projects = ref<string[]>([])
  const project = ref('')
  const endpoint = computed(() => api + '/projects/' + encodeURIComponent(project.value))
  const sources = ref<Record<string, Source>>({})
  const name = ref('')
  const source = ref('')
  const revision = ref('')
  const catalog = ref<Catalog>()
  const selected = ref<string[]>([])
  const filter = ref('')
  const preview = ref<{ path: string; text: string }>()
  const error = ref('')
  const message = ref('')
  const busy = ref(false)
  const installed = computed(() =>
    Object.hasOwn(sources.value, name.value) ? sources.value[name.value] : undefined,
  )
  const visible = computed(
    () =>
      catalog.value?.paths.filter((path) =>
        path.toLowerCase().includes(filter.value.trim().toLowerCase()),
      ) ?? [],
  )
  const dependencies = computed(() =>
    /CLAUDE_PLUGIN_ROOT|mcp__|allowed-tools:.*\bAgent\b|\$ARGUMENTS/.test(
      preview.value?.text ?? '',
    ),
  )

  async function run(work: () => Promise<void>) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    message.value = ''
    try {
      await work()
    } catch (e) {
      error.value = refusalText(e)
    } finally {
      busy.value = false
    }
  }
  function clearCatalog() {
    catalog.value = undefined
    selected.value = []
    filter.value = ''
    preview.value = undefined
  }
  function reset() {
    clearCatalog()
    name.value = ''
    source.value = ''
    revision.value = ''
    message.value = ''
    error.value = ''
  }
  return {
    projects,
    project,
    endpoint,
    sources,
    name,
    source,
    revision,
    catalog,
    selected,
    filter,
    preview,
    error,
    message,
    busy,
    installed,
    visible,
    dependencies,
    reset,
    clearCatalog,
    run,
  }
}

function catalogActions(state: ReturnType<typeof skillState>) {
  const {
    run,
    sources,
    name,
    source,
    revision,
    clearCatalog,
    catalog,
    selected,
    installed,
    message,
    preview,
  } = state
  function browse(alias?: string, latest = false) {
    void run(async () => {
      if (alias) {
        const item = sources.value[alias]
        if (!item) return
        name.value = alias
        source.value = item.source
        revision.value = latest ? '' : item.revision
      }
      clearCatalog()
      if (!source.value) throw new Error('Enter the original checkout path to manage this source.')
      const result = await post<Catalog>(api + '/catalog', {
        source: source.value,
        revision: revision.value || 'HEAD',
      })
      catalog.value = result
      revision.value = result.revision
      selected.value = installed.value?.paths.filter((path) => result.paths.includes(path)) ?? []
      if (installed.value)
        message.value =
          installed.value.revision === result.revision
            ? 'Viewing the installed revision.'
            : 'Different revision available. Review the selection before saving.'
    })
  }
  function inspect(path: string) {
    void run(async () => {
      preview.value = undefined
      const { text } = await post<{ text: string }>(api + '/preview', {
        source: source.value,
        revision: revision.value,
        path,
      })
      preview.value = { path, text }
    })
  }
  function toggle(path: string) {
    selected.value = selected.value.includes(path)
      ? selected.value.filter((p) => p !== path)
      : [...selected.value, path]
  }
  return { browse, inspect, toggle }
}

export function usePluginSkills() {
  const state = skillState()
  const {
    reset,
    sources,
    project,
    endpoint,
    run,
    projects,
    installed,
    name,
    source,
    revision,
    selected,
    message,
    busy,
  } = state
  async function refresh() {
    reset()
    sources.value = {}
    if (project.value) sources.value = await ask<Record<string, Source>>(endpoint.value)
  }
  function start() {
    void run(async () => {
      projects.value = await ask<string[]>(api)
      project.value = projects.value[0] ?? ''
      await refresh()
    })
  }
  onMounted(start)
  function save() {
    void run(async () => {
      if (
        installed.value &&
        !(await confirm('Replace the enabled skills and pinned revision for ' + name.value + '?', {
          title: 'Update source',
          verb: 'Update',
        }))
      )
        return
      const count = selected.value.length
      await act('POST', endpoint.value, {
        source: source.value,
        revision: revision.value,
        name: name.value,
        paths: selected.value,
      })
      await refresh()
      message.value = `Saved ${String(count)} skills for ${project.value}.`
    })
  }
  function remove(alias: string) {
    void run(async () => {
      if (
        !(await confirm('Remove ' + alias + ' from future runs in ' + project.value + '?', {
          title: 'Remove source',
          verb: 'Remove',
        }))
      )
        return
      await act('DELETE', endpoint.value + '/' + encodeURIComponent(alias))
      await refresh()
      message.value = 'Source removed.'
    })
  }
  function changeProject(value: string) {
    if (!busy.value) {
      project.value = value
      void run(refresh)
    }
  }
  return { ...state, ...catalogActions(state), start, save, remove, changeProject }
}
