<script setup lang="ts">
import { Button } from '@/components/ui/button'

// Keep a dialog's opener focusable while its last successful read is stale.
// Opening a fresh form from that read would let it overwrite the saved change.
defineProps<{ blocked?: string | undefined }>()
const emit = defineEmits<{ edit: [event: MouseEvent] }>()
defineSlots<{ default(): unknown }>()
</script>

<template>
  <Button
    type="button"
    aria-haspopup="dialog"
    :aria-disabled="blocked ? true : undefined"
    :aria-description="blocked || undefined"
    :title="blocked || undefined"
    class="aria-disabled:opacity-50"
    @click="!blocked && emit('edit', $event)"
    ><slot
  /></Button>
</template>
