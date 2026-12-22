<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { act, ask } from '@/lib/actions'
import { refusalText } from '@/lib/notice'
import { Button } from '@/components/ui/button'
import EmptyLine from '@/components/EmptyLine.vue'
import DisclosureButton from '@/components/DisclosureButton.vue'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { FieldLabel, FieldError } from '@/components/ui/field'
import { Empty, EmptyDescription, EmptyHeader } from '@/components/ui/empty'
import { Checkbox } from '@/components/ui/checkbox'
import { Spinner } from '@/components/ui/spinner'

interface Selection {
  available: string[]
  selected: string[] | null
}

const { base } = defineProps<{ base: string }>()
const uid = useId()
const url = base + '/plugin-skills'
const open = ref(false)
const saved = ref<Selection>()
const available = computed(() => saved.value?.available ?? [])
const selected = ref<string[]>([])
const inherit = ref(true)
const reading = ref(false)
const sending = ref(false)
const busy = computed(() => reading.value || sending.value)
const readError = ref('')
const refusal = ref('')
const status = ref('')

// null inherits the repository. An explicit empty selection disables every skill.
const dirty = computed(() => {
  if (!saved.value) return false
  const before = saved.value.selected
  if (inherit.value) return before !== null
  return (
    before?.length !== selected.value.length ||
    before.some((path) => !selected.value.includes(path))
  )
})
const unavailable = computed(() =>
  inherit.value ? [] : selected.value.filter((path) => !available.value.includes(path)),
)
const canSave = computed(
  () => dirty.value && !busy.value && !readError.value && !unavailable.value.length,
)

function resetFeedback() {
  status.value = ''
  refusal.value = ''
}
function discard() {
  resetFeedback()
  inherit.value = saved.value?.selected === null
  selected.value = saved.value?.selected ?? available.value
}

function paths(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((item) => typeof item === 'string')
}

async function read() {
  if (busy.value) return
  reading.value = true
  resetFeedback()
  readError.value = ''
  try {
    const result = await ask<Selection>(url)
    if (!paths(result.available) || (result.selected !== null && !paths(result.selected))) {
      readError.value = 'Factory returned an invalid ticket skill list.'
      return
    }
    const keep = dirty.value
    saved.value = result
    if (!keep) discard()
  } catch (error) {
    readError.value = refusalText(error)
  } finally {
    reading.value = false
  }
}

async function save() {
  if (!canSave.value) return
  sending.value = true
  resetFeedback()
  const choice = inherit.value ? null : selected.value
  try {
    await act('PUT', url, { selected: choice })
    saved.value = { available: available.value, selected: choice }
    status.value = 'Saved for future runs.'
  } catch (error) {
    refusal.value = refusalText(error)
  } finally {
    sending.value = false
  }
}

function defaults(value: boolean) {
  resetFeedback()
  inherit.value = value
}
function toggle(path: string) {
  resetFeedback()
  selected.value = selected.value.includes(path)
    ? selected.value.filter((p) => p !== path)
    : [...selected.value, path]
}
function removeUnavailable() {
  resetFeedback()
  selected.value = selected.value.filter((path) => available.value.includes(path))
}
</script>

<template>
  <Collapsible v-model:open="open" class="text-sm" @update:open="$event && read()">
    <div class="flex flex-wrap items-center gap-2">
      <DisclosureButton variant="outline" size="sm">Plugin skills</DisclosureButton>
      <output v-if="reading" aria-label="Skill request">Loading ticket skills…</output>
      <output v-else-if="sending" aria-label="Skill request">Saving ticket skills…</output>
      <span v-else-if="dirty" class="text-muted-foreground">Unsaved changes</span>
      <output v-else-if="status" aria-label="Ticket skills status">{{ status }}</output>
    </div>
    <div v-if="readError || refusal" class="mt-2 flex flex-wrap items-center gap-2">
      <FieldError class="wrap-anywhere">{{ readError || refusal }}</FieldError>
      <Button
        v-if="open"
        type="button"
        variant="secondary"
        size="sm"
        :disabled="busy"
        @click="void read()"
        >Read again</Button
      >
    </div>
    <CollapsibleContent class="mt-3 grid gap-3">
      <template v-if="saved">
        <FieldLabel :for="uid" class="flex items-center gap-3">
          <Checkbox
            :id="uid"
            :model-value="inherit"
            :disabled="busy"
            @update:model-value="defaults($event === true)"
          />Use repository defaults ({{ available.length }})
        </FieldLabel>
        <EmptyLine v-if="!available.length">
          <Empty>
            <EmptyHeader
              ><EmptyDescription
                >No plugin skills are enabled for this repository.</EmptyDescription
              ></EmptyHeader
            >
          </Empty>
        </EmptyLine>
        <template v-if="!inherit">
          <p class="text-muted-foreground">
            Select skills for this ticket. Leave all unchecked to disable plugin skills.
          </p>
          <div v-if="unavailable.length" class="flex flex-wrap items-center gap-2">
            <FieldError class="wrap-anywhere"
              >Unavailable skills • {{ unavailable.join(', ') }}</FieldError
            >
            <Button
              type="button"
              variant="secondary"
              size="sm"
              :disabled="busy"
              @click="removeUnavailable()"
              >Remove unavailable</Button
            >
          </div>
          <FieldLabel
            v-for="(path, index) in available"
            :key="path"
            :for="`${uid}-${index}`"
            class="flex items-center gap-3 break-all"
          >
            <Checkbox
              :id="`${uid}-${index}`"
              :disabled="busy"
              :model-value="selected.includes(path)"
              @update:model-value="toggle(path)"
            />{{ path }}
          </FieldLabel>
        </template>
        <div class="flex flex-wrap items-center gap-3">
          <Button
            type="button"
            variant="secondary"
            size="sm"
            :disabled="!canSave"
            @click="void save()"
          >
            <Spinner v-if="sending" data-icon="inline-start" aria-hidden="true" />Save ticket skills
          </Button>
          <Button
            v-if="dirty"
            type="button"
            variant="ghost"
            size="sm"
            :disabled="busy"
            @click="discard()"
            >Discard changes</Button
          >
          <RouterLink to="/agents?tab=skills" class="underline underline-offset-4"
            >Manage repository skills</RouterLink
          >
        </div>
      </template>
    </CollapsibleContent>
  </Collapsible>
</template>
