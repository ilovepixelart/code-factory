<script setup lang="ts">
import { ArrowRight01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Button, type ButtonVariants } from '@/components/ui/button'
import { CollapsibleTrigger } from '@/components/ui/collapsible'

const { variant = 'ghost', size = 'default' } = defineProps<{
  variant?: ButtonVariants['variant']
  size?: 'default' | 'sm' | 'xs'
}>()
defineSlots<{ default(): unknown }>()
</script>

<template>
  <CollapsibleTrigger as-child>
    <Button
      type="button"
      :variant="variant"
      :size="size"
      class="h-auto max-w-full justify-start text-left whitespace-normal pointer-coarse:min-h-10"
      :class="{ 'min-h-9': size === 'default', 'min-h-8': size === 'sm', 'min-h-6': size === 'xs' }"
    >
      <HugeiconsIcon
        :icon="ArrowRight01Icon"
        data-testid="disclosure-chevron"
        data-icon="inline-start"
        class="motion-safe:transition-transform group-data-[state=open]/button:rotate-90"
        aria-hidden="true"
      />
      <span class="min-w-0 wrap-anywhere"><slot /></span>
    </Button>
  </CollapsibleTrigger>
</template>
