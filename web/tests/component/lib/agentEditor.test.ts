import { mount } from '@vue/test-utils'
import { afterEach, expect, test, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import { useAgentEditor } from '@/lib/agentEditor'
import { clear, notice } from '@/lib/notice'
import { answer, stubFetch } from '../../support/board'

afterEach(clear)

function editor() {
  const changed = vi.fn()
  const hold = vi.fn()
  const view = mount(
    defineComponent({
      setup: () => useAgentEditor(ref('/api/agent-definitions/writer'), changed, hold),
      render: () => h('div'),
    }),
  )
  view.vm.editing = true
  return { view, changed, hold }
}

test('the editor serializes context writes and keeps a refused undo in the dialog', async () => {
  const sent = stubFetch((url) =>
    url.startsWith('/api/undo/')
      ? answer({ detail: 'This change has expired' }, 409)
      : answer({ notice: 'Restored', undo: 'u1' }),
  )
  const { view, changed, hold } = editor()
  const pending = view.vm.restore(123)
  await view.vm.send('PATCH', { name: 'other' })
  await view.vm.restore(124)
  expect(await pending).toEqual({ notice: 'Restored', undo: 'u1' })
  expect(view.vm.editing).toBe(true)
  await view.vm.undoRestore('u1')
  expect(view.vm.error).toBe('This change has expired')
  expect(notice.text).toBe('')
  expect(view.vm.busy).toBe(false)
  expect(changed).toHaveBeenCalledOnce()
  expect(sent).toEqual([
    { url: '/api/agent-definitions/writer/context/restore', method: 'POST', body: { at: 123 } },
    { url: '/api/undo/u1', method: 'POST', body: undefined },
  ])
  view.unmount()
  expect(hold.mock.calls.map((args) => args[0])).toEqual([true, false])
})

test.each([true, false])(
  'a context reply after Back reaches the page (accepted %s)',
  async (accepted) => {
    const message = accepted ? 'Restored' : 'History changed'
    stubFetch(() =>
      accepted ? answer({ notice: message, undo: 'u2' }) : answer({ detail: message }, 409),
    )
    const { view, changed } = editor()
    const pending = view.vm.restore(123)
    view.vm.editing = false
    await pending
    expect(notice.text).toBe(message)
    expect(notice.error).toBe(!accepted)
    expect(notice.undo).toBe(accepted ? 'u2' : null)
    expect(changed).toHaveBeenCalledTimes(accepted ? 1 : 0)
    view.unmount()
  },
)
