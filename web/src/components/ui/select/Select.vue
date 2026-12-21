<script setup lang="ts">
import { ArrowDown01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { cn } from 'cn'
import {
  SelectRoot,
  SelectTrigger,
  SelectValue,
  SelectIcon,
  SelectPortal,
  SelectContent,
  SelectViewport,
} from 'reka-ui'
import type { HTMLAttributes } from 'vue'
import { keyFor } from './value'

defineOptions({ inheritAttrs: false })
const props = defineProps<{
  modelValue?: string | number | null
  class?: HTMLAttributes['class']
  disabled?: boolean
  required?: boolean
  name?: string | undefined
}>()
const emit = defineEmits<{ 'update:modelValue': [value: string | number]; change: [] }>()
function update(key: unknown) {
  if (typeof key !== 'string' && typeof key !== 'number') return
  const value = typeof key === 'string' ? key.slice(1) : key
  if (value === props.modelValue) return
  emit('update:modelValue', value)
  emit('change')
}
</script>
<template>
  <SelectRoot
    :model-value="keyFor(modelValue ?? '')"
    :disabled="disabled"
    :required="required"
    @update:model-value="update"
  >
    <SelectTrigger
      v-bind="$attrs"
      data-slot="select-trigger"
      :data-value="modelValue"
      :class="
        cn(
          'border-input bg-transparent dark:bg-input/30 dark:hover:bg-input/50 focus-visible:border-ring focus-visible:ring-ring/50 aria-invalid:border-destructive flex h-9 w-fit min-w-0 max-w-full items-center justify-between gap-2 rounded-md border px-3 text-sm shadow-xs outline-none transition-colors focus-visible:ring-3 disabled:cursor-not-allowed disabled:opacity-50',
          props.class,
        )
      "
    >
      <SelectValue class="truncate text-left" />
      <SelectIcon as-child
        ><HugeiconsIcon
          :icon="ArrowDown01Icon"
          class="text-muted-foreground size-4 shrink-0"
          aria-hidden="true"
      /></SelectIcon>
    </SelectTrigger>
    <SelectPortal>
      <SelectContent
        position="popper"
        align="start"
        :side-offset="4"
        :collision-padding="8"
        data-slot="select-content"
        class="bg-popover text-popover-foreground z-50 max-h-[min(22rem,var(--reka-select-content-available-height))] max-w-[var(--reka-select-content-available-width)] min-w-[var(--reka-select-trigger-width)] overflow-hidden rounded-md border shadow-md data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95"
      >
        <SelectViewport class="p-1"><slot /></SelectViewport>
      </SelectContent>
    </SelectPortal>
  </SelectRoot>
  <input v-if="name" type="hidden" :name="name" :disabled="disabled" :value="modelValue ?? ''" />
</template>
