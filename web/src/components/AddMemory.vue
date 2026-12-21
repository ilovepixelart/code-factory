<script setup lang="ts">
import { nextTick, ref, useTemplateRef } from 'vue'
import { HugeiconsIcon } from '@hugeicons/vue'
import { PlusSignIcon } from '@hugeicons/core-free-icons'
import { act } from '@/lib/actions'
import { announce, failed, refusalText } from '@/lib/notice'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel } from '@/components/ui/field'
import { Select, SelectItem } from '@/components/ui/select'
import MemoryForm, { type MemoryDraft } from './MemoryForm.vue'
const props = defineProps<{ repositories: string[]; selected: string }>()
const emit = defineEmits<{ changed: [] }>()
const repository = ref('')

const adding = ref(false)
const choices = ref<string[]>([])
const addButton = useTemplateRef('addButton')
const addBusy = ref(false)
const addError = ref('')
const blank: MemoryDraft = { kind: 'rule', statement: '', why: '', source: '', guard: '' }

async function add(draft: MemoryDraft): Promise<void> {
  if (addBusy.value || !choices.value.includes(repository.value)) return
  addBusy.value = true
  addError.value = ''
  try {
    announce(await act('POST', '/api/memory', { repository: repository.value, ...draft }))
    closeAdd()
  } catch (error_) {
    addError.value = refusalText(error_)
    if (!adding.value) failed(addError.value)
  }
  addBusy.value = false
  emit('changed')
}

// The form's fields leave with it: the keyboard goes back to the button that opened it.
function closeAdd(): void {
  adding.value = false
  void nextTick(() => addButton.value?.$el.focus())
}

function openAdd(): void {
  addError.value = ''
  choices.value = props.repositories
  repository.value = choices.value.includes(props.selected)
    ? props.selected
    : (choices.value[0] ?? '')
  adding.value = true
}
</script>
<template>
  <Button
    ref="addButton"
    type="button"
    aria-haspopup="dialog"
    :disabled="addBusy || !repositories.length"
    @click="openAdd()"
  >
    <HugeiconsIcon :icon="PlusSignIcon" data-icon="inline-start" aria-hidden="true" />Add an entry
  </Button>
  <MemoryForm
    v-if="adding"
    :description="
      choices.length > 1 ? 'Choose where to save this memory and when to load it.' : repository
    "
    name="Add an entry"
    :start="blank"
    submit="Add"
    require-source
    :error="addError"
    :busy="addBusy"
    @save="add($event)"
    @cancel="closeAdd()"
  >
    <Field v-if="choices.length > 1" class="min-w-0">
      <FieldLabel id="memory-add-repository-label" for="memory-add-repository"
        >Repository</FieldLabel
      >
      <Select
        id="memory-add-repository"
        aria-labelledby="memory-add-repository-label"
        :model-value="repository"
        class="w-full min-w-0"
        @update:model-value="repository = String($event)"
      >
        <SelectItem v-for="name in choices" :key="name" :value="name">
          {{ name }}
        </SelectItem>
      </Select>
    </Field>
  </MemoryForm>
</template>
