import { computed, ref, type Ref } from 'vue'
import { useEventListener } from '@vueuse/core'
import { ask, Refused } from './actions'
import { latest } from './latest'
import { loadText, saveText } from './storage'

const last = 'codeFactoryLastRepository'

async function names(): Promise<string[]> {
  // Legacy boards lack the registry. Their list includes historical ticket names,
  // so never substitute it for a failed or unauthorized registry read.
  const listed = await ask<unknown>('/api/projects').catch((error: unknown) => {
    if (error instanceof Refused && error.status === 404) return ask<unknown>('/api/repositories')
    throw error
  })
  if (!Array.isArray(listed) || !listed.every((name) => typeof name === 'string' && name.trim())) {
    throw new TypeError('Invalid repository list')
  }
  return listed
}

export function useTicketRepositories(
  ticket: { repository: string },
  extra: Ref<string[]>,
  targets: Readonly<Ref<string[]>>,
  open: Readonly<Ref<boolean>>,
  busy: Readonly<Ref<boolean>>,
) {
  const repositories = ref<string[]>([])
  const reads = latest()
  const reading = ref(false)
  const readFailed = ref(false)
  const unavailable = computed(() =>
    targets.value.filter((name) => name && !repositories.value.includes(name)),
  )
  const problem = computed(() => {
    if (readFailed.value)
      return 'Could not load repositories. Try again to continue with this draft.'
    if (reading.value || !unavailable.value.length) return ''
    return 'Unavailable repositories • ' + unavailable.value.join(', ')
  })
  const ready = computed(() => !reading.value && !problem.value && !!ticket.repository)
  let requested: string | undefined

  async function refresh() {
    const current = reads.take()
    reading.value = true
    readFailed.value = false
    try {
      const listed = await names()
      if (!current() || !open.value) return
      if (!ticket.repository && !repositories.value.length) {
        // An explicit target can disappear between a readiness scan and this read.
        // Keep it visible and block submission until the user chooses a replacement.
        const lastUsed = loadText(last) ?? ''
        ticket.repository = requested ?? (listed.includes(lastUsed) ? lastUsed : (listed[0] ?? ''))
      }
      repositories.value = listed
    } catch {
      if (current()) readFailed.value = true
    } finally {
      if (current()) reading.value = false
    }
  }

  function begin(repository?: string) {
    requested = repository
    repositories.value = []
    return refresh()
  }
  function removeMissing() {
    requested = undefined
    const valid = targets.value.filter((name) => repositories.value.includes(name))
    ticket.repository = valid[0] ?? ''
    extra.value = valid.slice(1)
  }

  // Onboarding opens in another tab. Never silently drop or replace draft targets.
  useEventListener(window, 'focus', () => {
    if (open.value && !busy.value && !reading.value) void refresh()
  })
  return {
    repositories,
    reading,
    readFailed,
    problem,
    ready,
    begin,
    refresh,
    removeMissing,
    remember: (name: string) => {
      saveText(last, name)
    },
  }
}
