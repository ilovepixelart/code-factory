<script setup lang="ts">
defineSlots<{ default: () => unknown }>()
</script>

<template>
  <div
    data-empty-line
    class="rounded-lg bg-muted/40 *:data-[slot=empty]:p-4 **:data-[slot=empty-header]:grid **:data-[slot=empty-header]:grid-cols-[auto_minmax(0,1fr)] **:data-[slot=empty-header]:items-center **:data-[slot=empty-header]:gap-x-2 **:data-[slot=empty-header]:gap-y-1 **:data-[slot=empty-header]:text-left **:data-[slot=empty-media]:mb-0 **:data-[slot=empty-media]:size-5 **:data-[slot=empty-media]:bg-transparent **:data-[slot=empty-title]:text-sm **:data-[slot=empty-description]:col-start-2"
  >
    <slot />
  </div>
</template>
