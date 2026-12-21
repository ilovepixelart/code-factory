<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Field, FieldDescription, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'

const props = defineProps<{ site: string; busy: string; locked: boolean }>()
const emit = defineEmits<{ save: [site: string] }>()
const current = computed(() => (props.site ? 'https://' + props.site : ''))
const draft = ref('')
watch(
  current,
  (value) => {
    draft.value = value
  },
  { immediate: true },
)
const changed = computed(() => !!draft.value.trim() && draft.value.trim() !== current.value)
function save() {
  if (!props.locked && !props.busy && changed.value) emit('save', draft.value.trim())
}
</script>

<template>
  <Field>
    <FieldLabel for="jira-site">Jira site URL</FieldLabel>
    <div class="flex flex-col gap-2 sm:flex-row">
      <Input
        id="jira-site"
        aria-label="Jira site URL"
        :model-value="draft"
        inputmode="url"
        autocomplete="off"
        autocapitalize="none"
        :spellcheck="false"
        maxlength="255"
        placeholder="https://acme.atlassian.net"
        aria-describedby="jira-site-help"
        :readonly="locked"
        :disabled="!!busy"
        @update:model-value="draft = String($event)"
        @keydown.enter.prevent="save()"
      />
      <Button
        v-if="!locked"
        type="button"
        variant="outline"
        :disabled="!!busy || !changed"
        @click="save()"
      >
        {{ busy === 'site' ? 'Saving…' : 'Save site' }}
      </Button>
    </div>
    <FieldDescription id="jira-site-help">
      <template v-if="locked">Managed by CODE_FACTORY_ATLASSIAN_SITE on this Factory.</template>
      <template v-else
        >Enter the site address without an issue or page path. Jira and Confluence share this
        site.</template
      >
    </FieldDescription>
  </Field>
</template>
