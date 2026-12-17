import { computed, ref } from 'vue'
import { post } from './actions'
export interface Detail {
  description: string
  dependencies?: boolean
  blocked?: boolean
}
type Details = Record<string, Detail>
export interface Catalog {
  stages?: Record<string, string[]>
  revision: string
  paths: string[]
}
export function pluginName(path: string) {
  return path.split('/').slice(0, -3).join('/') || 'Root'
}
function skillMetadata() {
  const details = ref<Details>({})
  let last: { source: string; revision: string } | undefined
  async function describe(source: string, result: Catalog) {
    if (last?.source === source && last.revision === result.revision) return
    const found: Details = {}
    for (let i = 0; i < result.paths.length; i += 64) {
      const paths = result.paths.slice(i, i + 64)
      const page = await post<Details>('/api/plugin-skills/details', {
        source,
        revision: result.revision,
        paths,
      })
      Object.assign(found, page)
    }
    details.value = found
    last = { source, revision: result.revision }
  }

  return { details, describe }
}
export function picker() {
  const catalog = ref<Catalog>()
  const { details, describe } = skillMetadata()
  const stages = ref<Record<string, string[]>>({})
  const selected = ref<string[]>([])
  const filter = ref('')
  const plugin = ref('')
  const onlySelected = ref(false)
  const preview = ref<{ path: string; text: string }>()
  const plugins = computed(() => Array.from(new Set(catalog.value?.paths.map(pluginName))))
  const visible = computed(
    () =>
      catalog.value?.paths.filter(
        (path) =>
          (!onlySelected.value || selected.value.includes(path)) &&
          (!plugin.value || pluginName(path) === plugin.value) &&
          (path + ' ' + (details.value[path]?.description ?? ''))
            .toLowerCase()
            .includes(filter.value.trim().toLowerCase()),
      ) ?? [],
  )
  const dependencies = computed(() =>
    /CLAUDE_PLUGIN_ROOT|mcp__|allowed-tools:.*\bAgent\b|\$ARGUMENTS/.test(
      preview.value?.text ?? '',
    ),
  )
  function toggle(path: string) {
    selected.value = selected.value.includes(path)
      ? selected.value.filter((p) => p !== path)
      : [...selected.value, path]
  }
  function stageChoices() {
    return Object.fromEntries(
      selected.value.flatMap((path) =>
        stages.value[path]?.length ? [[path, stages.value[path]] as const] : [],
      ),
    )
  }
  function clear() {
    stages.value = {}
    catalog.value = undefined
    selected.value = []
    preview.value = undefined
    filter.value = ''
    plugin.value = ''
    onlySelected.value = false
  }
  return {
    stages,
    stageChoices,
    describe,
    details,
    catalog,
    selected,
    filter,
    plugin,
    onlySelected,
    preview,
    plugins,
    visible,
    dependencies,
    toggle,
    clear,
  }
}
