import { computed, onScopeDispose, ref, shallowRef, watch, type Ref } from 'vue'
import { ask } from './actions'
import type { ConnectionStatus } from './connections'
import { refusalText } from './notice'

/** Keep the last successful status through a failed check, but only on tabs that show it. */
export function useConnectionProbe(
  needsConnections: Readonly<Ref<boolean>>,
  pending: Readonly<Ref<boolean>>,
) {
  const status = shallowRef<(ConnectionStatus & { receivedAt: string }) | null>(null)
  const checking = ref(false)
  const checkRefusal = ref('')
  const checkFailed = computed(() => `The connection check failed: ${checkRefusal.value}`)
  let probe: AbortController | undefined

  async function check(): Promise<void> {
    if (!needsConnections.value) return
    probe?.abort()
    probe = new AbortController()
    const { signal } = probe
    checking.value = true
    checkRefusal.value = ''
    try {
      const read = await ask<ConnectionStatus>('/api/connection-status', signal)
      if (!signal.aborted) status.value = { ...read, receivedAt: new Date().toLocaleString() }
    } catch (error_) {
      if (!signal.aborted) checkRefusal.value = refusalText(error_)
    } finally {
      if (!signal.aborted) checking.value = false
    }
  }

  // Only Agents and Connections show reach. A tab switch between them reuses the same probe.
  onScopeDispose(() => probe?.abort())
  watch(
    [needsConnections, pending],
    ([needed, reading]) => {
      if (!needed) {
        probe?.abort()
        checking.value = false
        status.value = null
        checkRefusal.value = ''
      } else if (!reading) void check()
    },
    { immediate: true },
  )

  return { status, checking, checkRefusal, checkFailed, check }
}
