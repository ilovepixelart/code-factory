<script setup lang="ts">
import { Badge } from '@/components/ui/badge'
import SectionCard from './SectionCard.vue'
defineProps<{ history: { label: string; elapsed: number; ok: boolean }[] }>()
</script>
<template>
  <SectionCard :count="history.length" heading="mcp-history" title="Recent checks in this tab">
    <ol class="divide-y">
      <li v-for="(item, index) in history" :key="index" class="flex items-center gap-3 py-2">
        <span class="grow">{{ item.label }}</span
        ><span class="text-muted-foreground tabular-nums">{{ item.elapsed }} ms</span>
        <Badge :variant="item.ok ? 'success' : 'warning'">{{
          item.ok ? 'Completed' : 'Failed'
        }}</Badge>
      </li>
    </ol>
  </SectionCard>
</template>
