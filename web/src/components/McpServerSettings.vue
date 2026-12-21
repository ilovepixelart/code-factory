<script setup lang="ts">
import { onBeforeMount, ref, useTemplateRef } from 'vue'
import { Button } from '@/components/ui/button'
import { Field, FieldGroup, FieldLabel, FieldDescription } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { useMountedEditor } from '@/lib/overlayHistory'
import { useReturnFocus } from '@/lib/returnFocus'
import EditorDialog from './EditorDialog.vue'
import type { Connection } from './mcpConfig'

const props = defineProps<{ server: Connection; busy: boolean; error: string }>()
const emit = defineEmits<{
  save: [settings: Pick<Connection, 'name' | 'timeout_seconds'>]
  cancel: []
}>()
const open = useMountedEditor(() => {
  emit('cancel')
})
useReturnFocus()
const name = ref('')
const timeout = ref('')
onBeforeMount(() => {
  name.value = props.server.name
  timeout.value = String(props.server.timeout_seconds)
})
const nameField = useTemplateRef<InstanceType<typeof Input>>('nameField')
function focusName() {
  const field = nameField.value?.$el as HTMLInputElement | undefined
  field?.focus()
}
function save() {
  if (open.value && !props.busy && name.value.trim())
    emit('save', { name: name.value.trim(), timeout_seconds: Number(timeout.value) })
}
</script>
<template>
  <EditorDialog
    v-model:open="open"
    :title="'Edit ' + server.name"
    description="Change the server name or timeout. Credentials and permissions stay with this destination."
    :focus-field="focusName"
    :busy="busy"
    :error="error"
    @submit="save()"
  >
    <fieldset class="min-w-0" :disabled="busy">
      <FieldGroup class="gap-4">
        <Field>
          <FieldLabel :for="'label-' + server.id">Name</FieldLabel>
          <Input
            :id="'label-' + server.id"
            ref="nameField"
            :model-value="name"
            required
            maxlength="64"
            autocomplete="off"
            @update:model-value="name = String($event)"
          />
        </Field>
        <Field>
          <FieldLabel :for="'timeout-' + server.id">Request timeout in seconds</FieldLabel>
          <Input
            :id="'timeout-' + server.id"
            type="number"
            min="1"
            max="120"
            required
            :model-value="timeout"
            @update:model-value="timeout = String($event)"
          />
        </Field>
        <div class="grid gap-2">
          <p class="font-medium wrap-anywhere">{{ server.url }}</p>
          <FieldDescription>For a different destination, add a new server.</FieldDescription>
          <FieldDescription v-if="server.url.startsWith('https://')" class="wrap-anywhere">
            Set an optional bearer token on the Factory host with
            <code>uv run code-factory secret set {{ server.credential }}</code>
          </FieldDescription>
        </div>
      </FieldGroup>
    </fieldset>
    <template #submit
      ><Button type="submit" :disabled="busy || !name.trim()" :aria-busy="busy">
        <Spinner v-if="busy" data-icon="inline-start" aria-hidden="true" />Save</Button
      ></template
    >
  </EditorDialog>
</template>
