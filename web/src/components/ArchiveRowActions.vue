<script setup lang="ts">
import { ArrowLeft02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { usePressed } from '../lib/pressed'

// An archived ticket's actions in the Archive table: Restore while it is archived.
const { id, archived, busy } = defineProps<{ id: string; archived: boolean; busy: boolean }>()
const emit = defineEmits<{ restore: [] }>()
const { press, spins } = usePressed()
</script>

<template>
  <div class="inline-flex items-center gap-1">
    <Button
      v-if="archived"
      type="button"
      variant="outline"
      class="gap-1.5"
      :aria-label="`Restore ${id}`"
      :title="`Put ${id} back on the board`"
      :disabled="busy"
      @click="press('restore', () => emit('restore'))"
    >
      <Spinner v-if="spins('restore', busy)" data-icon="inline-start" />
      <HugeiconsIcon
        v-else
        :icon="ArrowLeft02Icon"
        data-icon="inline-start"
        aria-hidden="true"
      />Restore
    </Button>
  </div>
</template>
