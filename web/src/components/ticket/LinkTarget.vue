<script setup lang="ts">
import { Badge } from '@/components/ui/badge'

// A picker option and a linked ticket share the same label, title and stage.
defineProps<{ label: string; title: string; stage: string }>()
</script>

<template>
  <span class="@container/target min-w-0 flex-1">
    <span class="flex items-center gap-x-2 gap-y-1 @max-xs/target:flex-wrap">
      <span class="max-w-full shrink-0 font-mono text-sm wrap-anywhere">{{ label }}</span>
      <span
        v-if="title"
        class="min-w-0 wrap-anywhere @max-xs/target:order-last @max-xs/target:basis-full @xs/target:truncate"
        :title="title"
        >{{ title }}</span
      >
      <Badge v-if="stage" variant="outline" class="shrink-0">{{ stage }}</Badge>
    </span>
  </span>
</template>
