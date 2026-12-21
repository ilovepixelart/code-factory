<script setup lang="ts">
import StatusBadge from '../StatusBadge.vue'
import { computed } from 'vue'
import { runStageLabel, type Stage } from '../../lib/board'
import { count, span } from '../../lib/format'
import type { ActivityEntry } from '../../lib/ticket'
import { statusWord } from '../../lib/status_tone'
import StageGlyph from '../StageGlyph.vue'
import RunMemory from './RunMemory.vue'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Button } from '@/components/ui/button'

// One run in a ticket's activity (CF-1075): who ran it on what, how it ended, what it took.
const { entry, now } = defineProps<{ entry: ActivityEntry; now: number }>()

const stage = computed(() => (entry.stage ?? '') as Stage)
const outcome = computed(() => {
  const said = entry.outcome ?? 'running'
  return said === 'failed' &&
    !entry.text &&
    entry.exit_code !== null &&
    entry.exit_code !== undefined
    ? `failed · exit ${String(entry.exit_code)}`
    : said
})
const meta = computed(() =>
  [
    typeof entry.duration === 'number' ? span(entry.duration) : '',
    typeof entry.tokens === 'number' ? `${count(entry.tokens)} tokens` : '',
  ]
    .filter(Boolean)
    .join(' · '),
)
</script>

<template>
  <div class="flex flex-wrap items-center gap-x-3 gap-y-1" data-run>
    <span class="font-medium">{{ entry.agent || 'Agent' }}</span>
    <span v-if="entry.model" class="font-mono text-muted-foreground text-sm">{{
      entry.model
    }}</span>
    <span class="text-muted-foreground inline-flex items-center gap-1.5 text-sm"
      ><StageGlyph :stage="stage" decorative />{{ runStageLabel(stage)
      }}<template v-if="(entry.iteration ?? 1) > 1">
        · iteration {{ entry.iteration }}</template
      ></span
    >
    <code v-if="entry.head" :title="entry.head" class="text-sm text-muted-foreground">
      {{ entry.head.slice(0, 8) }}
    </code>
    <StatusBadge :state="entry.outcome ?? 'running'">{{ statusWord(outcome) }}</StatusBadge>
    <span v-if="meta" class="text-muted-foreground text-sm tabular-nums">{{ meta }}</span>
    <span class="ml-auto flex items-center gap-2" data-age>
      <Button
        v-if="entry.run"
        as-child
        variant="ghost"
        size="xs"
        target="_blank"
        rel="noopener noreferrer"
        ><a :href="`/api/runs/${encodeURIComponent(entry.run)}/log`">Log</a></Button
      >
      <span
        class="text-muted-foreground text-sm tabular-nums"
        :title="new Date(entry.at * 1000).toISOString()"
        >{{ span(now - entry.at) }} ago</span
      >
    </span>
    <Collapsible v-if="entry.skills" data-skills class="w-full text-sm">
      <CollapsibleTrigger as-child
        ><Button
          type="button"
          variant="ghost"
          size="xs"
          class="h-auto max-w-full whitespace-normal text-left"
        >
          Repository skills · {{ entry.skills.offered.length }} of
          {{ entry.skills.candidates }} offered
          <template v-if="entry.skills.requested.length">
            · {{ entry.skills.requested.length }}
            {{ entry.skills.requested.length === 1 ? 'read request' : 'read requests' }}</template
          >
        </Button></CollapsibleTrigger
      >
      <CollapsibleContent class="mt-2 flex flex-col gap-1 border-l pl-3">
        <p class="text-muted-foreground">
          {{ entry.skills.explicit ? 'Configured selection' : 'Automatic discovery' }} at
          <code :title="entry.skills.revision">{{ entry.skills.revision.slice(0, 8) }}</code>
        </p>
        <p v-for="path in entry.skills.offered" :key="path" class="break-all">
          <code>{{ path }}</code>
          <span v-if="entry.skills.inline.includes(path)"> · Included in prompt</span>
          <span v-if="entry.skills.requested.includes(path)"> · Read requested</span>
        </p>
        <p class="text-muted-foreground">
          After the run ends, Factory checks the last MiB of its log for Git read requests. A
          request alone cannot confirm that the agent followed the instructions.
        </p>
      </CollapsibleContent>
    </Collapsible>
    <RunMemory :memory="entry.memory" :context-at="entry.context_at ?? null" :now="now" />
  </div>
</template>
