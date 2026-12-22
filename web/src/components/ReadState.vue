<script setup lang="ts">
import { ref, watch } from 'vue'
import ActionAlert from '@/components/ActionAlert.vue'
import { AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import ReadSkeleton, { type ReadShape } from './ReadSkeleton.vue'

// A page's read before its answer: the outline of its sections while it is read, or why there is
// no answer and a way to read again.
const {
  what,
  failed = '',
  shape = 'document',
  restartable,
} = defineProps<{
  what: string
  failed?: string
  shape?: ReadShape
  /** Only for first reads whose retry handler cancels the pending request. */
  restartable?: boolean
}>()
const emit = defineEmits<{ retry: [] }>()
const attempt = ref(0)
const slow = ref(false)
const offer = ref(false)
watch(
  [() => what, () => failed, () => restartable, attempt],
  (_, __, cleanup) => {
    slow.value = false
    offer.value = false
    if (failed) return
    const explain = setTimeout(() => (slow.value = true), 2000)
    const retry = restartable ? setTimeout(() => (offer.value = true), 8000) : undefined
    cleanup(() => {
      clearTimeout(explain)
      clearTimeout(retry)
    })
  },
  { immediate: true },
)

function restart() {
  attempt.value++
  emit('retry')
}
</script>

<template>
  <div v-if="failed" class="page-wide">
    <ActionAlert variant="destructive">
      <AlertTitle>{{ failed }}</AlertTitle>
      <template #action>
        <Button type="button" variant="secondary" size="sm" data-read-again @click="emit('retry')">
          Read again
        </Button>
      </template>
    </ActionAlert>
  </div>
  <div v-else class="page-wide">
    <div class="mb-2 flex min-h-8 flex-wrap items-center gap-2 text-sm text-muted-foreground">
      <span aria-live="polite" :class="{ 'sr-only': !slow }">{{
        slow ? `Still reading ${what}…` : `Reading ${what}`
      }}</span>
      <Button
        v-if="offer"
        type="button"
        variant="secondary"
        size="sm"
        data-read-again
        @click="restart()"
      >
        Read again
      </Button>
    </div>
    <div aria-busy="true">
      <ReadSkeleton :shape="shape" />
    </div>
  </div>
</template>
