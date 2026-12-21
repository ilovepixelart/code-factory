<script setup lang="ts">
import { computed, ref, useTemplateRef } from 'vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Field, FieldLabel, FieldDescription, FieldGroup } from '@/components/ui/field'
import { Spinner } from '@/components/ui/spinner'
import { useMountedEditor } from '@/lib/overlayHistory'
import { useReturnFocus } from '@/lib/returnFocus'
import type { MarketplaceDraft } from '@/lib/pluginSkills'
import EditorDialog from './EditorDialog.vue'

const props = defineProps<{ busy: boolean; error: string }>()
const emit = defineEmits<{ connect: [draft: MarketplaceDraft]; cancel: [] }>()
const open = useMountedEditor(() => {
  emit('cancel')
})
useReturnFocus()
const name = ref('')
const source = ref('')
const revision = ref('')
const nameField = useTemplateRef<InstanceType<typeof Input>>('nameField')
function focusName() {
  const input = nameField.value?.$el as HTMLInputElement | undefined
  input?.focus()
}
const ready = computed(() => !!name.value.trim() && !!source.value.trim())
const invalid = ref('')
function submit() {
  if (!open.value || props.busy || !ready.value) return
  const checkout = source.value.trim()
  if (!checkout.startsWith('/') && !/^https:\/\/github\.com\/[\w-]+\/[\w.-]+$/.test(checkout)) {
    invalid.value = 'Use an absolute checkout path or a public GitHub URL without credentials.'
    return
  }
  invalid.value = ''
  emit('connect', {
    name: name.value.trim(),
    source: checkout,
    revision: revision.value.trim() || 'HEAD',
  })
}
</script>

<template>
  <EditorDialog
    v-model:open="open"
    title="Add marketplace"
    description="Connect a source of skills. Review and enable them separately for each repository."
    :busy="busy"
    :error="invalid || error"
    error-id="marketplace-error"
    :focus-field="focusName"
    @submit="submit()"
  >
    <fieldset class="min-w-0" :disabled="busy">
      <FieldGroup class="gap-4">
        <Field>
          <FieldLabel id="plugin-name-label" for="plugin-name">Source name</FieldLabel>
          <Input
            id="plugin-name"
            ref="nameField"
            aria-labelledby="plugin-name-label"
            required
            maxlength="64"
            pattern="[a-z0-9][a-z0-9_\-]{0,63}"
            autocomplete="off"
            autocapitalize="none"
            :spellcheck="false"
            placeholder="team"
            aria-describedby="plugin-name-help"
            :model-value="name"
            @update:model-value="name = String($event)"
          />
          <FieldDescription id="plugin-name-help"
            >Start with a lowercase letter or number. You can also use hyphens and
            underscores.</FieldDescription
          >
        </Field>
        <Field :data-invalid="invalid ? true : undefined">
          <FieldLabel id="plugin-source-label" for="plugin-source"
            >Checkout path or public GitHub URL</FieldLabel
          >
          <Input
            id="plugin-source"
            aria-labelledby="plugin-source-label"
            required
            maxlength="4096"
            placeholder="https://github.com/owner/repo"
            autocomplete="off"
            autocapitalize="none"
            :spellcheck="false"
            :aria-invalid="!!invalid"
            :aria-describedby="
              invalid ? 'plugin-source-help marketplace-error' : 'plugin-source-help'
            "
            :model-value="source"
            @update:model-value="source = String($event)"
          />
          <FieldDescription id="plugin-source-help"
            >For private sources, use the absolute path to a trusted checkout on the Factory host.
            Only committed SKILL.md files are imported.</FieldDescription
          >
        </Field>
        <Field>
          <FieldLabel id="plugin-revision-label" for="plugin-revision"
            >Commit (optional)</FieldLabel
          >
          <Input
            id="plugin-revision"
            aria-labelledby="plugin-revision-label"
            placeholder="HEAD"
            autocomplete="off"
            autocapitalize="none"
            :spellcheck="false"
            maxlength="64"
            pattern="HEAD|[a-f0-9]{40}|[a-f0-9]{64}"
            aria-describedby="plugin-revision-help"
            :model-value="revision"
            @update:model-value="revision = String($event)"
          />
          <FieldDescription id="plugin-revision-help"
            >Use the full commit ID or leave blank for HEAD. Pull local changes before checking for
            updates.</FieldDescription
          >
        </Field>
      </FieldGroup>
    </fieldset>
    <template #submit
      ><Button type="submit" :disabled="!ready || busy" :aria-busy="busy">
        <Spinner v-if="busy" aria-hidden="true" data-icon="inline-start" />Connect marketplace
      </Button></template
    >
  </EditorDialog>
</template>
