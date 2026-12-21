<script setup lang="ts">
import { ref } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import { Checkbox } from '@/components/ui/checkbox'
import { Button } from '@/components/ui/button'
import { FieldLabel, FieldError } from '@/components/ui/field'
import RepositoryEditor from './RepositoryEditor.vue'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Settings02Icon } from '@hugeicons/core-free-icons'
import { ask, post } from '@/lib/actions'
import { keys } from '@/lib/queryKeys'
const props = defineProps<{ name: string }>()
interface Settings {
  origin: string | null
  revision: number
  config: string
  allow_override: boolean
  override_keys: string[]
  problem: string
}
const state = ref<Settings>()
const text = ref('')
const saved = ref(false)
const override = ref(false)
const error = ref('')
const busy = ref(false)
const client = useQueryClient()
function setOverride(value: boolean) {
  override.value = value
  saved.value = false
}
function toggle() {
  if (!state.value) {
    void change()
    return
  }
  state.value = undefined
  error.value = ''
}
async function change(save = false) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  saved.value = false
  const url = `/api/projects/${encodeURIComponent(props.name)}/settings`
  try {
    const result = save
      ? await post<Settings>(url, {
          revision: state.value?.revision,
          config: text.value,
          allow_override: override.value,
        })
      : await ask<Settings>(url)
    state.value = result
    text.value = result.config
    override.value = result.allow_override
    saved.value = save
    if (save)
      await Promise.all(
        [keys.board, ['project-health']].map((queryKey) => client.invalidateQueries({ queryKey })),
      )
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Unable to load settings.'
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div class="mt-3 grid justify-items-start gap-3">
    <Button
      type="button"
      variant="outline"
      size="sm"
      :aria-expanded="!!state"
      :aria-label="'Repository settings for ' + name"
      :disabled="busy"
      @click="toggle()"
    >
      <HugeiconsIcon :icon="Settings02Icon" data-icon="inline-start" aria-hidden="true" />{{
        state ? 'Close settings' : 'Repository settings'
      }}</Button
    >
    <form
      v-if="state"
      class="grid w-full min-w-0 gap-4 rounded-lg border bg-muted/20 p-4"
      @submit.prevent="change(true)"
    >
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
      <FieldLabel
        :for="'override-' + name"
        class="flex items-start gap-2 rounded-md border bg-background p-3"
      >
        <Checkbox
          :id="'override-' + name"
          :model-value="override"
          :disabled="busy"
          class="mt-1"
          @update:model-value="setOverride($event === true)"
        />
        <span class="grid gap-1"
          ><strong>Allow TOML overrides</strong>
          <span class="text-muted-foreground"
            >Trust .code-factory/config.toml in this checkout to override saved keys, including
            commands and permissions. Lists replace saved lists.</span
          >
          <span v-if="override && state.override_keys.length" class="break-all"
            >Overridden keys · {{ state.override_keys.join(', ') }}</span
          >
        </span>
      </FieldLabel>
      <FieldError v-if="override && state.problem">{{ state.problem }}</FieldError>
      <fieldset :disabled="busy" class="min-w-0">
        <RepositoryEditor
          v-model="text"
          :overrides="override ? state.override_keys : []"
          @update:model-value="saved = false"
        />
      </fieldset>
      <p class="text-muted-foreground">
        Only save trusted commands. Keep tokens in the credential store. Changes apply on the next
        settings read.
      </p>
      <div class="flex flex-wrap items-center gap-3">
        <Button
          type="submit"
          :disabled="
            busy ||
            (state.revision > 0 && state.config === text && override === state.allow_override)
          "
          >{{ state.revision ? 'Save settings' : 'Save to database' }}</Button
        >
        <Button type="button" variant="outline" :disabled="busy" @click="change()"
          >Reload saved settings</Button
        >
        <span v-if="saved" aria-live="polite">Saved</span>
      </div>
    </form>
    <FieldError v-if="error">{{ error }}</FieldError>
  </div>
</template>
