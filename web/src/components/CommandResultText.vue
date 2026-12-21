<script setup lang="ts">
defineProps<{ label: string; hint: string }>()
</script>
<template>
  <span class="min-w-0 flex-1 whitespace-normal wrap-anywhere" :title="label">{{ label }}</span>
  <span class="max-w-[45%] truncate text-muted-foreground" :title="hint">{{ hint }}</span>
</template>
