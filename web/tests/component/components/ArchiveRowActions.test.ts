import { mount } from '@vue/test-utils'
import { describe, expect, test } from 'vitest'
import ArchiveRowActions from '@/components/ArchiveRowActions.vue'

const actions = (busy: boolean) =>
  mount(ArchiveRowActions, { props: { id: 'CF-7', archived: true, busy } })

const button = (view: ReturnType<typeof actions>, name: string) =>
  view.get(`[aria-label="${name}"]`)

describe('an archived row being sent', () => {
  // Historical test ID. The UI now offers only archive or restore, never delete.
  test('the_pressed_button_shows_a_spinner_and_both_are_disabled', async () => {
    const view = actions(false)

    await button(view, 'Restore CF-7').trigger('click')
    await view.setProps({ busy: true })

    expect(button(view, 'Restore CF-7').find('[role="status"]').exists()).toBe(true)
    expect(view.find('[aria-label="Delete CF-7"]').exists()).toBe(false)
    expect(button(view, 'Restore CF-7').attributes('disabled')).toBe('')
    expect(view.emitted('restore')).toHaveLength(1)
  })

  test('no_spinner_shows_once_the_row_is_sent', async () => {
    const view = actions(false)
    await button(view, 'Restore CF-7').trigger('click')
    await view.setProps({ busy: true })

    await view.setProps({ busy: false })

    expect(view.find('[role="status"]').exists()).toBe(false)
    expect(view.emitted('restore')).toHaveLength(1)
  })
})
