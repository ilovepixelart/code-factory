// The page's own confirmation dialog: a change that
// cannot be taken back is sent only once the person presses its confirming button.

import { reactive } from 'vue'

/** A custom prompt is a complete sentence. Only a removal with an Undo
 *  action takes a record name and the standard recovery hint. */
export interface Asking {
  title: string
  verb: string
  undoable?: boolean
}

const DELETE: Asking = { title: 'Delete ticket', verb: 'Delete', undoable: true }

export const question = reactive({
  text: '',
  undoable: false,
  title: DELETE.title,
  verb: DELETE.verb,
  answer: null as ((yes: boolean) => void) | null,
})

/** Ask; resolves true only when the person confirms. */
export function confirm(text: string, asking: Asking = DELETE): Promise<boolean> {
  question.answer?.(false)
  return new Promise((resolve) => {
    Object.assign(question, {
      text,
      ...asking,
      undoable: asking.undoable ?? false,
      answer: resolve,
    })
  })
}

export function answer(yes: boolean): void {
  const resolve = question.answer
  Object.assign(question, { text: '', answer: null })
  resolve?.(yes)
}
