import { ref } from 'vue'
import { act, ask, post, Refused } from './actions'
import { latest } from './latest'
import { refusalText, refused } from './notice'

interface SavedView {
  name: string
  query: string
}

// The command menu and the Views popover share one list, including its read order.
const views = ref<SavedView[]>([])
const reading = ref(false)
const readError = ref('')
const reads = latest()
const endpoint = '/api/views'

function isView(value: unknown): value is SavedView {
  return (
    typeof value === 'object' &&
    value !== null &&
    'name' in value &&
    typeof value.name === 'string' &&
    'query' in value &&
    typeof value.query === 'string'
  )
}

export function viewUrl(view: SavedView): string {
  return view.query ? `/tickets?${view.query}` : '/tickets'
}

export function useSavedViews() {
  async function refresh(feedback: 'inline' | 'notice' = 'notice'): Promise<void> {
    const current = reads.take()
    reading.value = true
    readError.value = ''
    try {
      const answer = await ask<unknown>(endpoint)
      if (!current()) return
      if (!Array.isArray(answer) || !answer.every(isView)) {
        throw new Refused('Saved views could not be read')
      }
      views.value = answer
    } catch (error) {
      if (!current()) return
      readError.value = refusalText(error)
      if (feedback === 'notice') refused(error)
    } finally {
      if (current()) reading.value = false
    }
  }

  // Keep accepted changes visible even if the subsequent read fails. Read again
  // never repeats the write, and a slower earlier read cannot undo it.
  async function save(name: string, query: string): Promise<void> {
    const view = { name: name.trim(), query }
    await post(endpoint, view)
    views.value = [...views.value.filter((prior) => prior.name !== view.name), view]
    await refresh('inline')
  }

  async function remove(name: string): Promise<void> {
    // Browsers normalize dot segments and the server decodes slashes before routing.
    // Preserve the existing path for ordinary names.
    const segment = name !== '.' && name !== '..' && !name.includes('/')
    await act('DELETE', endpoint + (segment ? '/' : '?name=') + encodeURIComponent(name))
    views.value = views.value.filter((view) => view.name !== name)
    await refresh('inline')
  }

  return { views, reading, readError, refresh, save, remove }
}
