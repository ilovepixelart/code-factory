<script setup lang="ts">
import { Card } from '@/components/ui/card'

defineProps<{ padded?: boolean }>()
defineSlots<{ default?: () => unknown }>()
</script>

<template>
  <Card :class="padded ? '' : 'gap-0 p-0 ring-1 ring-border/60'">
    <slot />
  </Card>
</template>
