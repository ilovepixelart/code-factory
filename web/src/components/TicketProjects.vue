<script setup lang="ts">
import { computed } from 'vue'
import { UnfoldMoreIcon, Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel } from '@/components/ui/field'
import {
  Combobox,
  ComboboxAnchor,
  ComboboxTrigger,
  ComboboxList,
  ComboboxInput,
  ComboboxEmpty,
  ComboboxViewport,
  ComboboxItem,
} from '@/components/ui/combobox'

const { id, projects } = defineProps<{ id: string; projects: string[] }>()
const primary = defineModel<string>({ required: true })
const extra = defineModel<string[]>('extra', { required: true })
const selected = computed(() => (primary.value ? [primary.value, ...extra.value] : []))
function update(values: unknown) {
  if (!Array.isArray(values) || values.length > 32) return
  const names = values.filter(
    (name): name is string => typeof name === 'string' && projects.includes(name),
  )
  primary.value = names[0] ?? ''
  extra.value = names.slice(1)
}
</script>
<template>
  <Field class="min-w-0">
    <FieldLabel :for="id">Projects</FieldLabel>
    <Combobox
      v-if="projects.length"
      multiple
      :model-value="selected"
      class="min-w-0"
      @update:model-value="update($event)"
    >
      <ComboboxAnchor as-child>
        <ComboboxTrigger as-child aria-label="Projects">
          <Button
            :id="id"
            :value="primary"
            type="button"
            variant="outline"
            class="w-full min-w-0 justify-between"
            :title="selected.join(', ')"
          >
            <span class="truncate">{{ selected.join(', ') || 'Choose projects' }}</span>
            <HugeiconsIcon
              :icon="UnfoldMoreIcon"
              data-icon="inline-end"
              class="opacity-50"
              aria-hidden="true"
            />
          </Button>
        </ComboboxTrigger>
      </ComboboxAnchor>
      <ComboboxList align="start" aria-label="Available projects" class="flex flex-col">
        <ComboboxInput
          aria-label="Search projects"
          placeholder="Search projects…"
          class="min-w-0"
        />
        <ComboboxViewport class="min-h-0">
          <ComboboxEmpty>No matching projects.</ComboboxEmpty>
          <ComboboxItem
            v-for="name in projects"
            :key="name"
            :value="name"
            :disabled="selected.length >= 32 && !selected.includes(name)"
          >
            <span
              aria-hidden="true"
              :data-selected="selected.includes(name)"
              class="flex size-4 shrink-0 items-center justify-center rounded-sm border border-input data-[selected=true]:border-primary data-[selected=true]:bg-primary data-[selected=true]:text-primary-foreground"
            >
              <HugeiconsIcon v-if="selected.includes(name)" :icon="Tick02Icon" class="size-3.5" />
            </span>
            <span class="break-all">{{ name }}</span>
          </ComboboxItem>
        </ComboboxViewport>
      </ComboboxList>
    </Combobox>
    <Button v-else as-child variant="outline"
      ><a :id="id" href="/projects" target="_blank" rel="noopener">Add project</a></Button
    >
  </Field>
</template>
