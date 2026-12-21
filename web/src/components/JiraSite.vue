<script setup lang="ts">
import { computed, ref } from 'vue'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { failed, refusalText } from '@/lib/notice'
import { useOverlay } from '@/lib/overlayHistory'
import EditorDialog from './EditorDialog.vue'

const props = defineProps<{
  site: string
  busy: string
  locked: boolean
  saveSite: (site: string) => Promise<void>
}>()
const current = computed(() => (props.site ? 'https://' + props.site : ''))
const title = computed(() => (current.value ? 'Edit Jira site' : 'Set Jira site'))
const draft = ref('')
const error = ref('')
const open = useOverlay()
const changed = computed(() => !!draft.value.trim() && draft.value.trim() !== current.value)
function edit() {
  draft.value = current.value
  error.value = ''
  open.value = true
}
async function save() {
  if (!open.value || props.locked || props.busy || !changed.value) return
  error.value = ''
  try {
    await props.saveSite(draft.value.trim())
    open.value = false
  } catch (reason) {
    error.value = refusalText(reason)
    if (!open.value) failed(error.value)
  }
}
</script>

<template>
  <div class="flex flex-wrap items-center justify-between gap-3">
    <div class="grid min-w-0 gap-1">
      <p class="font-medium wrap-anywhere">{{ current || 'No Jira site set' }}</p>
      <p v-if="locked" class="text-muted-foreground wrap-anywhere">
        Managed by CODE_FACTORY_ATLASSIAN_SITE on this Factory.
      </p>
    </div>
    <Button
      v-if="!locked"
      type="button"
      variant="outline"
      aria-haspopup="dialog"
      :disabled="!!busy"
      @click="edit()"
      >{{ title }}</Button
    >
  </div>
  <EditorDialog
    v-if="!locked"
    v-model:open="open"
    :title="title"
    description="Jira and Confluence share this site on this Factory."
    :busy="!!busy"
    :error="error"
    error-id="jira-site-error"
    @submit="save()"
  >
    <Field :data-invalid="error ? true : undefined">
      <FieldLabel id="jira-site-label" for="jira-site">Jira site URL</FieldLabel>
      <Input
        id="jira-site"
        aria-labelledby="jira-site-label"
        :model-value="draft"
        inputmode="url"
        autocomplete="off"
        autocapitalize="none"
        :spellcheck="false"
        maxlength="255"
        placeholder="https://acme.atlassian.net"
        :aria-describedby="error ? 'jira-site-help jira-site-error' : 'jira-site-help'"
        :aria-invalid="!!error"
        :disabled="!!busy"
        @update:model-value="draft = String($event)"
      />
      <FieldDescription id="jira-site-help"
        >Enter the site address without an issue or page path.</FieldDescription
      >
    </Field>
    <template #submit>
      <Button type="submit" :aria-busy="!!busy" :disabled="!!busy || !changed">
        <Spinner v-if="busy" data-icon="inline-start" aria-hidden="true" />Save site
      </Button>
    </template>
  </EditorDialog>
</template>
