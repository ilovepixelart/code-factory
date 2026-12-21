<script setup lang="ts">
import { computed } from 'vue'
import type { ContextVersion } from '../generated/ContextVersion'
import { CONTEXT_VERSIONS } from '../generated/Limits'
import { dayClock, thousands } from '../lib/format'
import { characters } from '../lib/roster'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'

const props = defineProps<{
  history: ContextVersion[]
  now: number
  busy: boolean
  restoring: number | null
}>()
const emit = defineEmits<{ restore: [version: ContextVersion] }>()
const viewing = defineModel<number | null>('viewing', { required: true })
const when = (at: number) => dayClock(at, props.now)
const historyTitle = computed(() => {
  const n = props.history.length
  const versions = `${String(n)} earlier version${n === 1 ? '' : 's'}`
  return n >= CONTEXT_VERSIONS
    ? `History (${versions}, the oldest dropped first)`
    : `History (${versions})`
})
</script>
<template>
  <Collapsible
    :unmount-on-hide="false"
    class="flex flex-col items-start gap-2 text-sm"
    data-history
  >
    <CollapsibleTrigger as-child
      ><Button type="button" variant="ghost" size="sm" class="h-auto whitespace-normal text-left">{{
        historyTitle
      }}</Button></CollapsibleTrigger
    >
    <CollapsibleContent class="min-w-0 self-stretch">
      <p class="text-muted-foreground">
        Restore replaces the saved context immediately. You can undo it here.
      </p>
      <ul class="mt-2 grid min-w-0 gap-3">
        <li v-for="version in history" :key="version.at" class="grid min-w-0 gap-2 px-3 py-2">
          <div class="flex flex-col gap-1 md:flex-row md:items-center md:justify-between">
            <span class="text-muted-foreground"
              >{{ when(version.at) }} ·
              {{ thousands(characters(version.context)) }} characters</span
            >
            <span class="flex gap-1">
              <Button
                type="button"
                variant="ghost"
                :aria-expanded="viewing === version.at"
                @click="viewing = viewing === version.at ? null : version.at"
              >
                {{ viewing === version.at ? 'Hide' : 'View' }}
                <span class="sr-only">the version of {{ when(version.at) }}</span>
              </Button>
              <Button
                type="button"
                variant="ghost"
                :disabled="restoring !== null || busy"
                @click="emit('restore', version)"
              >
                <Spinner
                  v-if="restoring === version.at"
                  aria-hidden="true"
                  data-icon="inline-start"
                />Restore
                <span class="sr-only">the version of {{ when(version.at) }}</span>
              </Button>
            </span>
          </div>
          <pre
            v-if="viewing === version.at"
            class="max-h-48 overflow-auto whitespace-pre-wrap font-mono text-xs leading-relaxed"
            >{{ version.context }}</pre>
        </li>
      </ul>
    </CollapsibleContent>
  </Collapsible>
</template>
