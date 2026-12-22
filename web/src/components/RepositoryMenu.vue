<script setup lang="ts">
import { UnfoldMoreIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Button } from '@/components/ui/button'
import {
  ComboboxAnchor,
  ComboboxTrigger,
  ComboboxList,
  ComboboxInput,
  ComboboxEmpty,
  ComboboxViewport,
} from '@/components/ui/combobox'

defineProps<{
  id: string
  label: string
  value: string
  selection: string
  placeholder: string
  query?: string
}>()
const emit = defineEmits<{ filter: [query: string] }>()
defineSlots<{ default: () => unknown }>()

// Open through the trigger so arrow keys focus search just as a click does.
function openFromArrow(event: KeyboardEvent) {
  if (event.currentTarget instanceof HTMLButtonElement) event.currentTarget.click()
}
</script>
<template>
  <ComboboxAnchor as-child>
    <ComboboxTrigger as-child :aria-label="label">
      <Button
        :id="id"
        :value="value"
        :data-value="value"
        :aria-describedby="`${id}-selection`"
        :title="selection"
        type="button"
        variant="outline"
        class="w-full min-w-0 justify-between"
        @keydown.down.up.prevent="openFromArrow($event)"
      >
        <span :id="`${id}-selection`" class="truncate">{{ selection || placeholder }}</span>
        <HugeiconsIcon
          :icon="UnfoldMoreIcon"
          data-icon="inline-end"
          class="opacity-50"
          aria-hidden="true"
        />
      </Button>
    </ComboboxTrigger>
  </ComboboxAnchor>
  <ComboboxList
    align="start"
    aria-label="Available repositories"
    :collision-padding="8"
    class="flex max-h-[min(18rem,var(--reka-combobox-content-available-height))] flex-col"
  >
    <ComboboxInput
      aria-label="Search repositories"
      placeholder="Search repositories…"
      class="min-w-0"
      v-bind="query === undefined ? {} : { modelValue: query }"
      @update:model-value="emit('filter', $event)"
    />
    <!-- Bound the first measurement too, before the popover knows its available height. -->
    <ComboboxViewport class="min-h-0 max-h-60">
      <ComboboxEmpty>Try a different repository name.</ComboboxEmpty>
      <slot />
    </ComboboxViewport>
  </ComboboxList>
</template>
