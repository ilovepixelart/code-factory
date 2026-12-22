<script setup lang="ts">
import { Alert, AlertAction, type AlertVariants } from '@/components/ui/alert'

// Read again and Resume agents need more room than the fixed corner of an Alert.
// Use the available width of this notice, including inside narrow ticket panels.
defineProps<{ variant?: AlertVariants['variant'] }>()
defineSlots<{ default(): unknown; action(): unknown }>()
</script>

<template>
  <Alert
    :variant="variant"
    class="@container/notice grid-cols-1 gap-x-3 wrap-anywhere has-data-[slot=alert-action]:pr-4"
  >
    <slot />
    <AlertAction
      class="static mt-2 @sm/notice:col-start-2 @sm/notice:row-span-2 @sm/notice:row-start-1 @sm/notice:mt-0 @sm/notice:self-center"
    >
      <slot name="action" />
    </AlertAction>
  </Alert>
</template>
