<script setup lang="ts">
import { ref, useId } from 'vue'
import { act, ask } from '@/lib/actions'
import { refusalText } from '@/lib/notice'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { FieldLabel, FieldError } from '@/components/ui/field'
import { Checkbox } from '@/components/ui/checkbox'

const { base } = defineProps<{ base: string }>()
const uid = useId()
const url = base + '/plugin-skills'
const available = ref<string[]>([])
const selected = ref<string[]>([])
const inherit = ref(true)
const busy = ref(false)
const error = ref('')
const status = ref('')
const loaded = ref(false)
async function update(save: boolean) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  status.value = ''
  try {
    if (save) {
      await act('PUT', url, { selected: inherit.value ? null : selected.value })
      status.value = 'Saved for future runs.'
    } else {
      loaded.value = false
      const result = await ask<{ available: string[]; selected: string[] | null }>(url)
      available.value = result.available
      inherit.value = result.selected === null
      selected.value = (result.selected ?? result.available).filter((path) =>
        result.available.includes(path),
      )
      loaded.value = true
    }
  } catch (e) {
    error.value = refusalText(e)
  } finally {
    busy.value = false
  }
}
function defaults(value: boolean) {
  inherit.value = value
  status.value = ''
}
function toggle(path: string) {
  status.value = ''
  selected.value = selected.value.includes(path)
    ? selected.value.filter((p) => p !== path)
    : [...selected.value, path]
}
</script>
<template>
  <Collapsible class="text-sm" @update:open="$event && update(false)">
    <CollapsibleTrigger as-child
      ><Button type="button" variant="outline" size="sm">Plugin skills</Button></CollapsibleTrigger
    >
    <CollapsibleContent class="mt-3 grid gap-3">
      <FieldError v-if="error">{{ error }}</FieldError>
      <output v-if="busy" aria-label="Skill request">Working…</output>
      <template v-if="loaded">
        <FieldLabel :for="uid" class="flex items-center gap-3"
          ><Checkbox
            :id="uid"
            :model-value="inherit"
            :disabled="busy"
            @update:model-value="defaults($event === true)"
          />Use repository defaults ({{ available.length }})</FieldLabel
        >
        <template v-if="!inherit">
          <p class="text-muted-foreground">
            Select skills for this ticket. Leave all unchecked to disable plugin skills.
          </p>
          <FieldLabel
            v-for="(path, index) in available"
            :key="path"
            :for="uid + String(index)"
            class="flex items-center gap-3 break-all"
            ><Checkbox
              :id="uid + String(index)"
              :disabled="busy"
              :model-value="selected.includes(path)"
              @update:model-value="toggle(path)"
            />{{ path }}</FieldLabel
          >
        </template>
        <div class="flex flex-wrap items-center gap-3">
          <Button type="button" variant="outline" size="sm" :disabled="busy" @click="update(true)"
            >Save ticket skills</Button
          >
          <RouterLink to="/agents?tab=skills" class="underline"
            >Manage repository skills</RouterLink
          >
          <output aria-label="Ticket skills status">{{ status }}</output>
        </div>
      </template>
    </CollapsibleContent>
  </Collapsible>
</template>
