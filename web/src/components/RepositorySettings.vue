<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import { Checkbox } from '@/components/ui/checkbox'
import { Button } from '@/components/ui/button'
import { FieldLabel, FieldError } from '@/components/ui/field'
import { useOverlay } from '@/lib/overlayHistory'
import { announce, failed } from '@/lib/notice'
import EditorDialog from './EditorDialog.vue'
import RepositoryEditor from './RepositoryEditor.vue'
import { ask, post } from '@/lib/actions'
import { keys } from '@/lib/queryKeys'
const emit = defineEmits<{ saved: [name: string] }>()
const name = ref('')
let opener: HTMLElement | null = null
interface Settings {
  origin: string | null
  revision: number
  config: string
  allow_override: boolean
  override_keys: string[]
  problem: string
}
const open = useOverlay()
const state = ref<Settings>()
const text = ref('')
const override = ref(false)
const error = ref('')
const saving = ref(false)
const loading = ref(false)
const client = useQueryClient()
const url = computed(() => `/api/projects/${encodeURIComponent(name.value)}/settings`)
const canSave = computed(
  () =>
    !!state.value &&
    !loading.value &&
    !saving.value &&
    (!state.value.revision ||
      state.value.config !== text.value ||
      state.value.allow_override !== override.value),
)
let pending: AbortController | undefined

// A late settings read from a previous open must never replace the current draft.
async function load() {
  const request = new AbortController()
  pending = request
  loading.value = true
  error.value = ''
  try {
    const result = await ask<Settings>(url.value, request.signal)
    if (request.signal.aborted) return
    state.value = result
    text.value = result.config
    override.value = result.allow_override
  } catch (e) {
    if (!request.signal.aborted)
      error.value = e instanceof Error ? e.message : 'Unable to load settings.'
  } finally {
    if (pending === request) loading.value = false
  }
}
function show(event: MouseEvent, repository: string) {
  if (saving.value || open.value) return
  opener = event.currentTarget as HTMLElement
  name.value = repository
  state.value = undefined
  open.value = true
  void load()
}
defineExpose({ show, saving })
watch(open, (shown) => {
  if (!shown) pending?.abort()
})
onBeforeUnmount(() => pending?.abort())

async function save() {
  if (!canSave.value || !state.value) return
  saving.value = true
  error.value = ''
  try {
    await post<Settings>(url.value, {
      revision: state.value.revision,
      config: text.value,
      allow_override: override.value,
    })
    open.value = false
    announce({ notice: `Settings saved for ${name.value}.`, undo: null })
    void client.invalidateQueries({ queryKey: keys.board })
    emit('saved', name.value)
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Unable to save settings.'
    if (!open.value) failed(error.value)
  } finally {
    saving.value = false
  }
}
</script>
<template>
  <EditorDialog
    v-model:open="open"
    title="Repository settings"
    :description="name"
    :opener="opener"
    size="wide"
    :error="error"
    :busy="saving"
    @submit="save()"
  >
    <output v-if="loading" aria-label="Settings">Loading settings…</output>
    <template v-if="state">
      <a
        v-if="state.origin"
        :href="state.origin"
        class="break-all underline underline-offset-4"
        target="_blank"
        rel="noopener noreferrer"
        >{{ state.origin }}</a
      >
      <p class="text-muted-foreground">
        {{
          state.revision
            ? 'Database settings · Revision ' + state.revision
            : 'Review the local settings before importing. Saving switches this checkout to database settings and leaves the file untouched.'
        }}
      </p>
      <FieldLabel :for="'override-' + name" class="flex items-start gap-2">
        <Checkbox
          :id="'override-' + name"
          :model-value="override"
          :disabled="saving || loading"
          class="mt-1"
          @update:model-value="override = $event === true"
        />
        <span class="grid gap-1"
          ><strong>Allow TOML overrides</strong>
          <span class="text-muted-foreground"
            >Trust .code-factory/config.toml in this checkout to override saved keys, including
            commands and permissions. Lists replace saved lists.</span
          >
          <span v-if="override && !state.allow_override">
            Saving validates the file. Reopen Settings to see which keys it overrides.
          </span>
          <span v-else-if="override && state.override_keys.length" class="wrap-anywhere">
            File takes priority for {{ state.override_keys.join(', ') }}. Your edits are saved in
            the database and take effect when the override is removed or disabled.
          </span>
          <span v-else-if="override && !state.problem"
            >No file overrides were found on this checkout.</span
          >
        </span>
      </FieldLabel>
      <FieldError v-if="override && state.problem">{{ state.problem }}</FieldError>
      <fieldset :disabled="saving || loading" class="min-w-0">
        <RepositoryEditor v-model="text" :overrides="override ? state.override_keys : []" />
      </fieldset>
      <p class="text-muted-foreground">
        Only save trusted commands. Keep tokens in the credential store. Changes apply on the next
        settings read.
      </p>
    </template>

    <template #secondary>
      <Button
        v-if="error || state"
        type="button"
        class="mr-auto"
        variant="ghost"
        :disabled="saving || loading"
        @click="load()"
      >
        <span v-if="state">Reload<span class="max-sm:sr-only"> saved settings</span></span>
        <span v-else>Try again</span>
      </Button>
    </template>
    <template #submit>
      <Button v-if="state" type="submit" :disabled="!canSave">
        <template v-if="saving">Saving…</template>
        <template v-else>{{ state.revision ? 'Save settings' : 'Save to database' }}</template>
      </Button>
    </template>
  </EditorDialog>
</template>
