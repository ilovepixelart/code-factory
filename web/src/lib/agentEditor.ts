import { onBeforeUnmount, ref, watch, type Ref } from 'vue'
import { act } from './actions'
import { announce, failed, refusalText, useAction } from './notice'

// The card owns all writes, even if Back dismisses the editor while a request is pending.
// A context change leaves the dialog open. Its confirmation and Undo belong inside that
// dialog, where they can still be reached by keyboard.
export function useAgentEditor(
  address: Ref<string>,
  changed: () => void,
  hold: (open: boolean) => void,
) {
  const editing = ref(false)
  watch(editing, hold, { flush: 'sync' })
  onBeforeUnmount(() => {
    editing.value = false
  })
  const { busy, error, send: sendTo } = useAction()
  async function send(method: 'PATCH' | 'DELETE', body?: object): Promise<void> {
    if (busy.value) return
    await sendTo(method, address.value, body, changed)
    if (!error.value) editing.value = false
  }

  async function changeContext(path: string, body?: object) {
    if (busy.value) return
    busy.value = true
    error.value = ''
    try {
      const answer = await act('POST', path, body)
      changed()
      if (!editing.value) announce(answer)
      return answer
    } catch (reason) {
      error.value = refusalText(reason)
      if (!editing.value) failed(error.value)
      return undefined
    } finally {
      busy.value = false
    }
  }
  const restore = (at: number) => changeContext(`${address.value}/context/restore`, { at })
  const undoRestore = (token: string) => changeContext(`/api/undo/${encodeURIComponent(token)}`)
  return { editing, busy, error, send, restore, undoRestore }
}
