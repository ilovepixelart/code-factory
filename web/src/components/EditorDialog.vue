<script setup lang="ts">
import { watch } from 'vue'
import { FieldError } from '@/components/ui/field'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog'

// The caller owns the draft and the useOverlay entry, so Back and Cancel close the same form.
// Only the fields scroll. Even on a short screen the name and the submit action stay visible.
const props = defineProps<{
  title: string
  description: string
  busy?: boolean
  error?: string
  errorId?: string
  size?: 'standard' | 'medium' | 'wide'
  novalidate?: boolean
  opener?: HTMLElement | null
  focusField?: () => void
}>()
const emit = defineEmits<{ submit: [event: Event]; cancel: [] }>()
defineSlots<{
  trigger?: () => unknown
  default: () => unknown
  secondary?: () => unknown
  submit?: () => unknown
}>()
const open = defineModel<boolean>('open', { required: true })
const widths = { standard: 'sm:max-w-xl', medium: 'sm:max-w-2xl', wide: 'sm:max-w-4xl' }
function cancel() {
  if (props.busy) return
  emit('cancel')
  open.value = false
}
let previous: HTMLElement | null = null
watch(
  open,
  (shown) => {
    if (shown)
      previous = document.activeElement instanceof HTMLElement ? document.activeElement : null
  },
  { immediate: true, flush: 'sync' },
)
function focus(event: Event) {
  if (!props.focusField) return
  event.preventDefault()
  props.focusField()
}
function restore(event: Event) {
  const target = props.opener ?? previous
  if (!target?.isConnected || target === document.body) return
  event.preventDefault()
  target.focus()
}
</script>
<template>
  <Dialog v-model:open="open">
    <DialogTrigger v-if="$slots.trigger" as-child><slot name="trigger" /></DialogTrigger>
    <DialogContent
      as="form"
      :aria-label="title"
      class="max-h-[calc(100dvh-2rem)] grid-rows-[auto_minmax(0,1fr)_auto] gap-0 overflow-hidden p-0"
      :class="widths[size ?? 'standard']"
      :novalidate="novalidate"
      :show-close-button="!busy"
      :aria-busy="busy"
      @submit.prevent="emit('submit', $event)"
      @open-auto-focus="focus($event)"
      @close-auto-focus="restore($event)"
      @escape-key-down="busy && $event.preventDefault()"
      @interact-outside="busy && $event.preventDefault()"
    >
      <DialogHeader class="min-w-0 border-b p-4 pr-12 wrap-anywhere sm:px-6 sm:pr-12">
        <DialogTitle>{{ title }}</DialogTitle>
        <DialogDescription>{{ description }}</DialogDescription>
      </DialogHeader>
      <div
        data-editor-body
        class="grid min-h-0 min-w-0 content-start gap-4 overflow-y-auto overscroll-contain p-4 sm:px-6"
      >
        <slot />
      </div>
      <DialogFooter class="flex-row flex-wrap justify-end border-t p-4 sm:px-6">
        <FieldError
          v-if="error"
          :id="errorId"
          class="max-h-[20dvh] basis-full overflow-auto wrap-anywhere"
          >{{ error }}</FieldError
        >
        <slot name="secondary" />
        <Button type="button" variant="outline" :disabled="busy" @click="cancel()">Cancel</Button>
        <slot name="submit" />
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
