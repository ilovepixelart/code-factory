<script setup lang="ts">
import { CancelCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from '@/components/ui/trace'

// Keep the failure visible. Expand the row to inspect the original log lines.
const { error, frames, label } = defineProps<{ error: string; frames: string[]; label: string }>()
</script>

<template>
  <Trace>
    <TraceCollapsible :unmount-on-hide="false">
      <TraceCollapsibleTrigger>
        <TraceLine status="error">
          <TraceIcon><HugeiconsIcon :icon="CancelCircleIcon" /></TraceIcon>
          <TraceTitle>{{ error }}</TraceTitle>
        </TraceLine>
      </TraceCollapsibleTrigger>
      <TraceCollapsibleContent>
        <div class="flex flex-col gap-2 rounded-md bg-muted p-3 font-mono text-xs text-foreground">
          <ol v-if="frames.length" :aria-label="label" class="max-h-56 overflow-auto">
            <li v-for="(frame, index) in frames" :key="index" class="wrap-anywhere">
              {{ frame }}
            </li>
          </ol>
        </div>
      </TraceCollapsibleContent>
    </TraceCollapsible>
  </Trace>
</template>
