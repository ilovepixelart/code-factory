<script setup lang="ts">
import { Empty, EmptyDescription, EmptyHeader } from '@/components/ui/empty'

defineSlots<{ default: () => unknown }>()
</script>

<template>
  <Empty role="status" class="px-2.5 py-1.5">
    <EmptyHeader>
      <EmptyDescription><slot /></EmptyDescription>
    </EmptyHeader>
  </Empty>
</template>
