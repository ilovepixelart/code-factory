<script setup lang="ts">
import StatusBadge from '../components/StatusBadge.vue'
import SectionCard from '../components/SectionCard.vue'
import { Activity01Icon, ArrowDown01Icon, HelpCircleIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { computed, inject, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import {
  Empty,
  EmptyContent,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from '@/components/ui/empty'
import ReadState from '../components/ReadState.vue'
import StartupLog from '../components/StartupLog.vue'
import SessionFacts from '../components/SessionFacts.vue'
import TurnContext from '../components/TurnContext.vue'
import TraceRows from '../components/TraceRows.vue'
import { ask } from '../lib/actions'
import type { Card as BoardCard } from '../lib/board'
import { clock, dur, short, thousands, trim } from '../lib/format'
import { useDeliveryClock } from '../lib/delivery'
import { BOARD } from '../lib/live'
import { useSessionTimeline } from '../lib/sessionTimeline'
import { useUsageWatch } from '../lib/teamLive'
import { usePageRead } from '../lib/queries'
import { keys } from '../lib/queryKeys'
import { turns, type Turn, type Usage } from '../lib/sessions'
import { Button } from '@/components/ui/button'
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from '@/components/ui/breadcrumb'
import { axisLength, traceRows } from '../lib/trace'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'

// One session: its facts, then its
// turns with their entries; the latest and failed turns open. Follows changes.
const route = useRoute()
const live = inject(BOARD)
live?.follow()
const id = computed(() => String(route.params.id ?? ''))
const { snapshot, readAt, contextAvailable, refresh, missing, failed, asking, showEarlier } =
  useSessionTimeline(id)
const clockMs = useDeliveryClock()
const now = computed(() => {
  const view = snapshot.value?.session
  if (view?.age_seconds === undefined) return clockMs.value / 1000
  // The shared one-second clock may have last ticked before the answer arrived.
  const elapsed = Math.max(0, clockMs.value - readAt.value) / 1000
  return view.last_event_at + view.age_seconds + elapsed
})
const session = computed(() => {
  const view = snapshot.value?.session
  if (view?.age_seconds === undefined || (view.state !== 'working' && view.state !== 'idle'))
    return view
  const quiet = now.value - view.last_event_at
  // Match sessions/rules/settle.py between committed events.
  if (quiet >= 3600) return { ...view, state: 'ended', stale: false }
  if (view.state === 'working' && quiet > 600) return { ...view, stale: true }
  return view
})
const entries = computed(() => snapshot.value?.entries ?? [])
const total = computed(() => snapshot.value?.total ?? 0)
const earlierPrompts = computed(() => snapshot.value?.earlier_prompts ?? 0)
// A turn the person opened or closed keeps that choice across refreshes, until the session changes.
const chosen = ref<Record<number, boolean>>({})

// Usage reads the whole transcript, seconds for a long session: the timeline does not wait on it.
const usageWhere = computed(() => `/api/sessions/usage?session=${encodeURIComponent(id.value)}`)
useUsageWatch(() => [id.value])
const used = usePageRead(
  () => keys.sessionUsage(usageWhere.value),
  (signal) => ask<Record<string, Usage>>(usageWhere.value, signal),
)
const usage = computed<Usage | null>(() => used.data.value?.[id.value] ?? null)

watch(id, () => {
  chosen.value = {}
})
// Once a read settles without the session, the heading says so instead of loading.
const heading = computed(() => {
  if (session.value) return session.value.repository || 'unknown repository'
  if (missing.value) return 'Session not found'
  return failed.value ? `Session ${short(id.value)}` : 'Loading…'
})
const grouped = computed(() => turns(entries.value, earlierPrompts.value).reverse())
const shownWords = computed(() => {
  const n = entries.value.length
  const turnCount = grouped.value.length
  const turnWords = `${thousands(turnCount)} ${turnCount === 1 ? 'turn' : 'turns'}`
  if (n < total.value) {
    return `${turnWords}, latest ${thousands(n)} of ${thousands(total.value)} entries`
  }
  return `${turnWords}, ${thousands(n)} ${n === 1 ? 'entry' : 'entries'}`
})
// A stale session runs nothing: its open turn reads stale, as the Sessions list calls it.
function outcomeOf(turn: Turn): string {
  return turn.outcome === 'running' && session.value?.stale ? 'stale' : turn.outcome
}
function isOpen(index: number, byDefault: boolean): boolean {
  return chosen.value[index] ?? byDefault
}
const ticket = computed<BoardCard | undefined>(() => {
  for (const cards of Object.values(live?.board.value?.columns ?? {})) {
    const found = cards.find((c) => c.sessions.some((s) => s.session_id === id.value))
    if (found) return found
  }
  return undefined
})
</script>

<template>
  <Teleport to="#header-title">
    <Breadcrumb class="min-w-0">
      <BreadcrumbList>
        <BreadcrumbItem>
          <BreadcrumbLink as-child><RouterLink to="/">Sessions</RouterLink></BreadcrumbLink>
        </BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem class="min-w-0">
          <h1 class="truncate" :title="heading">
            <BreadcrumbPage>{{ heading }}</BreadcrumbPage>
          </h1>
        </BreadcrumbItem>
      </BreadcrumbList>
    </Breadcrumb>
  </Teleport>
  <div v-if="missing" class="page-wide">
    <Empty>
      <EmptyHeader>
        <EmptyMedia variant="icon"
          ><HugeiconsIcon :icon="HelpCircleIcon" aria-hidden="true"
        /></EmptyMedia>
        <EmptyTitle>{{ `No session ${id}` }}</EmptyTitle>
        <EmptyDescription>Open Sessions to find another session.</EmptyDescription>
      </EmptyHeader>
      <EmptyContent>
        <Button as-child variant="secondary"><RouterLink to="/">Sessions</RouterLink></Button>
      </EmptyContent>
    </Empty>
  </div>
  <div v-else-if="session" id="timeline-region" class="page-wide">
    <ReadState
      v-if="failed"
      class="mb-4 p-0"
      what="the session"
      :failed="`${failed} Showing the last successful read.`"
      @retry="void refresh()"
    />
    <StartupLog v-if="ticket" :ticket="ticket" />
    <SessionFacts :session="session" :ticket="ticket" :usage="usage" :now="now" />
    <p
      v-if="contextAvailable && entries.length"
      class="text-sm text-muted-foreground"
      data-context-scope
    >
      Usage totals cover the session. Run receipts are unavailable in this timeline.
    </p>
    <SectionCard
      heading="timeline-heading"
      title="Timeline"
      :count="grouped.length"
      :description="shownWords"
      :empty="!grouped.length"
    >
      <template #empty>
        <Empty>
          <EmptyHeader>
            <EmptyMedia variant="icon"
              ><HugeiconsIcon :icon="Activity01Icon" aria-hidden="true"
            /></EmptyMedia>
            <EmptyTitle>No events yet</EmptyTitle>
            <EmptyDescription
              >Messages and tool calls appear here as the session runs.</EmptyDescription
            >
          </EmptyHeader>
        </Empty>
      </template>
      <ol v-if="grouped.length" :key="id" aria-label="Timeline" class="@container grid gap-3">
        <li v-for="turn in grouped" :key="turn.index" class="min-w-0 rounded-xl bg-card shadow-xs">
          <Collapsible
            :data-turn="turn.index"
            :open="isOpen(turn.index, turn.open_by_default)"
            :unmount-on-hide="false"
            @update:open="chosen[turn.index] = $event"
          >
            <CollapsibleTrigger
              class="group/turn flex w-full items-center gap-2 px-4 py-2.5 text-start text-sm"
            >
              <span class="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
                <span class="font-mono text-sm text-muted-foreground w-16 shrink-0">{{
                  clock(turn.started_at)
                }}</span>
                <span class="font-semibold">Turn {{ turn.index }}</span>
                <span v-if="turn.continued" class="text-muted-foreground">continued</span>
                <span v-else class="wrap-anywhere min-w-0" :title="turn.prompt_text">{{
                  trim(turn.prompt_text, 100) || 'no prompt captured'
                }}</span>
                <span class="text-muted-foreground text-sm"
                  >{{ turn.calls }} call{{ turn.calls !== 1 ? 's' : '' }}</span
                >
                <span v-if="turn.failed_calls" class="text-destructive text-sm"
                  >{{ turn.failed_calls }} failed</span
                >
                <span v-if="turn.duration_seconds !== null" class="text-muted-foreground text-sm">{{
                  dur(turn.duration_seconds)
                }}</span>
                <StatusBadge :state="outcomeOf(turn)" />
              </span>
              <HugeiconsIcon
                :icon="ArrowDown01Icon"
                class="ml-auto size-4 shrink-0 transition-transform group-data-[state=open]/turn:rotate-180"
                aria-hidden="true"
              />
            </CollapsibleTrigger>
            <CollapsibleContent class="px-4 pb-3">
              <TurnContext v-if="contextAvailable" :turn="turn" />
              <div
                class="flex flex-wrap items-center gap-x-3 gap-y-0.5 @4xl:grid @4xl:grid-cols-[4rem_1rem_minmax(0,1fr)_6.5rem_4.5rem_8.5rem_14rem] ml-8 pl-4 text-sm text-muted-foreground tabular-nums @max-4xl:hidden"
                aria-hidden="true"
              >
                <span class="@4xl:col-start-7 flex justify-between"
                  ><span>0s</span><span>{{ dur(axisLength(turn)) }}</span></span
                >
              </div>
              <ol
                :aria-label="`Entries of turn ${turn.index}`"
                class="ml-2 grid grid-cols-1 gap-1.5 pb-1 pl-3 @4xl:ml-8 @4xl:pl-4"
              >
                <TraceRows
                  :rows="traceRows(turn, session)"
                  :session-id="session.session_id"
                  :cwd="session.cwd"
                />
              </ol>
            </CollapsibleContent>
          </Collapsible>
        </li>
      </ol>
      <Button
        v-if="entries.length < total"
        type="button"
        variant="secondary"
        class="mt-2"
        :disabled="asking"
        @click="showEarlier()"
      >
        Show earlier
      </Button>
    </SectionCard>
  </div>
  <ReadState
    v-else
    :key="id"
    restartable
    what="the session"
    :failed="failed"
    @retry="void refresh()"
  />
</template>
