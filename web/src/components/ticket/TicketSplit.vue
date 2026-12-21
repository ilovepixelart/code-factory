<script setup lang="ts">
import { onBeforeUnmount, ref, useId, useTemplateRef } from 'vue'
import { act } from '@/lib/actions'
import { announce, failed, refusalText } from '@/lib/notice'
import { useOverlay } from '@/lib/overlayHistory'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel } from '@/components/ui/field'
import { Spinner } from '@/components/ui/spinner'
import { Textarea } from '@/components/ui/textarea'
import EditorDialog from '../EditorDialog.vue'
import { useTicketForm } from './context'

const { base, busy, refresh, task } = useTicketForm()
const uid = useId()
const open = useOverlay()
const brief = ref('')
const error = ref('')
const input = useTemplateRef<InstanceType<typeof Textarea>>('input')
let mounted = true
onBeforeUnmount(() => {
  mounted = false
})

function focusBrief() {
  const field = input.value?.$el as HTMLTextAreaElement | undefined
  field?.focus()
}
async function split() {
  if (!open.value || busy.value || !brief.value.trim()) return
  const target = base.value
  await task(async () => {
    error.value = ''
    try {
      announce(await act('POST', target + '/split', { brief: brief.value }))
    } catch (reason) {
      error.value = refusalText(reason)
      if (!mounted || !open.value) failed(error.value)
      return
    }
    brief.value = ''
    open.value = false
    if (!mounted || base.value !== target) return
    try {
      await refresh()
    } catch {
      failed('Split started. The ticket could not refresh.')
    }
  })
}
</script>

<template>
  <EditorDialog
    v-model:open="open"
    title="Split ticket"
    description="An agent will turn this brief into child tickets. They appear under Links as the agent creates them."
    :focus-field="focusBrief"
    :busy="busy"
    :error="error"
    :error-id="`${uid}-error`"
    @cancel="brief = ''"
    @submit="split()"
  >
    <template #trigger>
      <Button type="button" variant="ghost" :disabled="busy" @click="error = ''">Split</Button>
    </template>
    <Field :data-invalid="error ? true : undefined">
      <FieldLabel :id="`${uid}-label`" :for="`${uid}-brief`"
        >What to split this ticket into</FieldLabel
      >
      <Textarea
        :id="`${uid}-brief`"
        ref="input"
        :model-value="brief"
        name="brief"
        :aria-labelledby="`${uid}-label`"
        rows="6"
        required
        maxlength="100000"
        class="min-h-36"
        :disabled="busy"
        :aria-invalid="!!error"
        :aria-describedby="error ? `${uid}-error` : undefined"
        @update:model-value="brief = String($event)"
      />
    </Field>
    <template #submit>
      <Button type="submit" :disabled="busy || !brief.trim()" :aria-busy="busy">
        <Spinner v-if="busy" aria-hidden="true" data-icon="inline-start" />Start split
      </Button>
    </template>
  </EditorDialog>
</template>
