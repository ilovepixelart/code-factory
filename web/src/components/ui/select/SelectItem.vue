<script setup lang="ts">
import { Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { SelectItem, SelectItemIndicator, SelectItemText } from 'reka-ui'
import { keyFor } from './value'
defineProps<{ value: string | number; disabled?: boolean }>()
</script>
<template>
  <SelectItem
    :value="keyFor(value)"
    :data-value="value"
    :disabled="disabled"
    data-slot="select-item"
    class="data-highlighted:bg-accent data-highlighted:text-accent-foreground relative flex cursor-default items-center rounded-sm py-1.5 pr-8 pl-2 text-sm outline-hidden select-none data-disabled:pointer-events-none data-disabled:opacity-50"
  >
    <SelectItemText class="[overflow-wrap:anywhere]"><slot /></SelectItemText>
    <SelectItemIndicator class="absolute right-2"
      ><HugeiconsIcon :icon="Tick02Icon" class="size-4" aria-hidden="true"
    /></SelectItemIndicator>
  </SelectItem>
</template>
