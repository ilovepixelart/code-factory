<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { ask } from '../../lib/actions'
import { keys } from '../../lib/queryKeys'
import { refusalText } from '../../lib/notice'
import { FieldError } from '@/components/ui/field'
import { Button } from '@/components/ui/button'
import { SECTIONS, type Inbox, type Section } from '../../lib/metrics'
import { clock, cost, span } from '../../lib/format'
import { agentHeading } from './inbox'

const { inbox, now } = defineProps<{ inbox: Inbox; now: number }>()
interface DailyBrief {
  as_of: number
  merged_tickets: number
  merged_pulls: number
  runs: number
  failed: number
  priced: number
  usd: number | null
  estimated: boolean
}
const open = ref(false)
const path = '/api/factory/daily'
const {
  data: daily,
  isFetching,
  error,
  refetch,
} = useQuery({
  queryKey: keys.factory(path, null),
  queryFn: ({ signal }) => ask<DailyBrief>(path, signal),
  enabled: open,
  staleTime: 60000,
})
const labels: Record<Section, string> = {
  main: 'Failing main',
  questions: 'Questions',
  permissions: 'Permissions',
  rules: 'Rules',
  memory: 'Memory proposals',
  sessions: 'Waiting sessions',
  get stopped() {
    return agentHeading(inbox.stopped)
  },
  screens: 'Screens',
  mergeable: 'Ready to merge',
  failing: 'Failing PRs',
  idle: 'Idle PRs',
  reviews: 'Ready for review',
  diagnoses: 'Diagnoses',
}
const priorities = [
  { label: 'Failures and blocked work', sections: ['main', 'failing', 'stopped', 'diagnoses'] },
  {
    label: 'Owner decisions',
    sections: ['questions', 'permissions', 'sessions', 'rules', 'memory'],
  },
  { label: 'Review and delivery', sections: ['screens', 'reviews', 'mergeable', 'idle'] },
]
const groups = computed(() =>
  SECTIONS.flatMap((section) => {
    const items = inbox[section]
    if (!items?.length) return []
    const oldest = items.reduce<number | null>(
      (at, item) => (item.since !== null && (at === null || item.since < at) ? item.since : at),
      null,
    )
    return [{ section, count: items.length, oldest }]
  }),
)

const batches = computed(() =>
  priorities
    .map((batch) => ({
      ...batch,
      items: groups.value.filter((group) => batch.sections.includes(group.section)),
    }))
    .filter((batch) => batch.items.length),
)

function jump(section: Section) {
  const heading = document.getElementById(`inbox-${section}`)
  if (!heading) return
  heading.tabIndex = -1
  heading.focus({ preventScroll: true })
  const area = heading.closest('[data-scroller]')
  if (area)
    area.scrollTop += heading.getBoundingClientRect().top - area.getBoundingClientRect().top - 16
}
</script>

<template>
  <div class="grid gap-2">
    <div class="flex flex-wrap items-center gap-2">
      <Button
        type="button"
        variant="secondary"
        size="sm"
        :aria-expanded="open"
        @click="open = !open"
      >
        Past 24 hours
      </Button>
      <output v-if="open && isFetching" aria-label="Delivery recap status" class="text-sm"
        >Loading recap…</output
      >
      <Button
        v-if="open && error"
        type="button"
        variant="outline"
        size="sm"
        :disabled="isFetching"
        @click="void refetch()"
        >Retry</Button
      >
      <span v-if="open && daily" class="text-sm text-muted-foreground"
        >As of {{ clock(daily.as_of) }}</span
      >
    </div>
    <FieldError v-if="open && error">{{ refusalText(error) }}</FieldError>
    <section
      v-if="open && daily"
      aria-label="Delivery recap"
      class="grid gap-2 text-sm sm:grid-cols-3"
    >
      <p>
        <strong>{{ daily.merged_tickets }}</strong> tickets merged across
        {{ daily.merged_pulls }} PRs
      </p>
      <p>
        <strong>{{ daily.runs }}</strong> board runs started · {{ daily.failed }} failed
      </p>
      <p>
        <strong>{{
          daily.usd === null ? 'Spend unknown' : cost(daily.usd, daily.estimated)
        }}</strong>
        · {{ daily.priced }} of {{ daily.runs }} runs priced
      </p>
    </section>
    <nav v-if="groups.length > 1" aria-label="Inbox summary" class="grid gap-3">
      <div v-for="batch in batches" :key="batch.label" class="flex flex-wrap items-center gap-2">
        <span class="text-sm font-medium max-sm:basis-full sm:w-48">{{ batch.label }}</span>
        <Button
          v-for="group in batch.items"
          :key="group.section"
          type="button"
          variant="outline"
          size="sm"
          @click="jump(group.section)"
        >
          {{ labels[group.section] }} · {{ group.count }}
          <span v-if="group.oldest !== null" class="text-muted-foreground font-normal">
            oldest {{ span(Math.max(0, now - group.oldest)) }}
          </span>
        </Button>
      </div>
    </nav>
  </div>
</template>
