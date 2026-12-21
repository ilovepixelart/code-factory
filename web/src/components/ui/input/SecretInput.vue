<script setup lang="ts">
// Keep secrets out of Vue models, emitted events and persisted form state.
import { useTemplateRef } from 'vue'
const input = useTemplateRef<HTMLInputElement>('input')
function take() {
  const element = input.value
  if (!element) return ''
  const value = element.value
  element.value = ''
  return value
}
defineExpose({ take, focus: () => input.value?.focus() })
</script>
<template>
  <input
    ref="input"
    type="password"
    autocomplete="new-password"
    spellcheck="false"
    data-slot="input"
    class="h-9 w-full min-w-0 rounded-md border border-input bg-transparent px-2.5 py-1 shadow-xs outline-none focus-visible:ring-3 focus-visible:ring-ring/50 disabled:opacity-60 dark:bg-input/30"
  />
</template>
