<script setup lang="ts">
import { GitPullRequestIcon, Tick02Icon, UnavailableIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { computed } from 'vue'
import { STAGE_LABELS, pullNumber as numberOf, queueWords, type Stage } from '../../lib/board'
import { span } from '../../lib/format'
import type { TicketView } from '../../lib/ticket'
import { Button } from '@/components/ui/button'
import { Alert, AlertAction, AlertDescription, AlertTitle } from '@/components/ui/alert'
import SchedulerPass from './SchedulerPass.vue'
import DeliveryStatus from '../DeliveryStatus.vue'
import StageGlyph from '../StageGlyph.vue'
import PullSize from '../PullSize.vue'
import StatusBadge from '../StatusBadge.vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { deliveryStatus, useDeliveryClock } from '../../lib/delivery'
import { keys } from '../../lib/queryKeys'
import { failedStep, failureWords, mergeItems as itemsOfMerge } from '../../lib/standing'
import { useTicketForm } from './context'

// Where the ticket stands, under its title (CF-1200), said once: one line of its stage (glyph, column
// and since when, what holds it, its queue place) with Archived, Blocked, its delivery and its pull
// request beside it; a quiet line of its time in each column and the conflict check; a failed ship or
// merge and a conflict found as an Alert; at Review, what the merge waits on. An archived ticket has
// no card and shows the stage line alone.
const { view } = defineProps<{ view: TicketView }>()

const COLUMNS: Stage[] = ['spec', 'build', 'review']

const card = computed(() => view.card ?? null)
// What holds it; empty when nothing does, and the `needs` clause is left out.
const hold = computed(() => card.value?.hold?.detail ?? '')
const queue = computed(() => (card.value ? queueWords(card.value) : ''))
const times = computed(() =>
  COLUMNS.map((column) => {
    const seconds = view.columns?.[column as 'spec' | 'build' | 'review'] ?? null
    const current = column === view.current_stage
    // A ticket in a column whose move was never recorded is there now, for an unknown time.
    if (seconds === null) return { column, text: current ? 'now' : 'not entered' }
    return { column, text: current ? `${span(seconds)} now` : span(seconds) }
  }),
)
// The column it is in and for how long; a column whose move was never recorded has no duration.
const stageLine = computed(() => {
  const label = STAGE_LABELS[view.current_stage]
  const seconds = view.columns?.[view.current_stage as 'spec' | 'build' | 'review'] ?? null
  return seconds === null ? `In ${label}` : `${label} for ${span(seconds)}`
})
// A failed ship or merge, with the press that tries it again; what a merge at Review waits on. The
// board's merge keeps the final word and refuses with its reason.
const { send, busy } = useTicketForm()
const clock = useDeliveryClock()
const event = computed(() => card.value?.delivery_event)
const failure = computed(() => failureWords(event.value, clock.value / 1000))
const failed = computed(() => failedStep(event.value))
const pull = computed(() => card.value?.pull ?? null)
const client = useQueryClient()
const findingsKey = computed(() => keys.findings(view.repository, String(view.ticket.id)))
const findings = useQuery<{ findings?: { state: string }[] }>({
  queryKey: findingsKey,
  enabled: false,
})
const findingsUnavailable = computed(
  () =>
    findings.isError.value ||
    (!findings.isPending.value && !Array.isArray(findings.data.value?.findings)),
)
const mergeItems = computed(() => {
  if (view.current_stage !== 'review' || !card.value) return []
  if (findingsUnavailable.value) return itemsOfMerge(card.value, 'unavailable')
  const listed = findings.data.value?.findings
  if (!Array.isArray(listed)) return itemsOfMerge(card.value, 'pending')
  const open = listed.filter((f) => f.state === 'open').length
  return itemsOfMerge(card.value, open)
})
const mergeReady = computed(
  () => mergeItems.value.length > 0 && mergeItems.value.every((item) => item.done),
)
const previousReview = computed(() => {
  const reviewed = view.merge_receipt?.reviewed
  return pull.value?.state === 'open' && pull.value.head && reviewed !== pull.value.head
    ? reviewed
    : null
})
const pullNumber = computed(() => (pull.value ? numberOf(pull.value.url) : ''))
const conflict = computed(() => view.status?.conflict ?? null)
const stage = computed((): Stage => view.current_stage)
const archived = computed(() => Boolean(view.ticket.archived))
const blocked = computed(() => Boolean(view.ticket.blocked))
// A missing queue entry alone does not establish that the scheduler has stopped.
const idle = computed(() => {
  const current = card.value
  return (
    current?.repository_path &&
    ['spec', 'build'].includes(stage.value) &&
    !archived.value &&
    !blocked.value &&
    !view.checking &&
    !view.runs.length &&
    !view.subagents?.length &&
    !current.queue &&
    !current.limited_until &&
    !current.links?.open_blockers.length &&
    !deliveryStatus(current)
  )
})
const lastEvent = computed(() =>
  view.activity.find((entry) => entry.sentence && !entry.kind.startsWith('context_')),
)
</script>

<template>
  <section aria-label="Status" class="grid grid-cols-1 gap-3 wrap-anywhere">
    <Alert v-if="card?.repository_path === '' && !archived && COLUMNS.includes(stage)" role="note">
      <AlertTitle>Track the checkout to resume automatic work</AlertTitle>
      <AlertDescription>
        From the {{ view.repository }} repository folder, run
        <code>code-factory track "$PWD"</code>.
      </AlertDescription>
    </Alert>
    <div class="flex flex-wrap items-center gap-x-3 gap-y-2">
      <span
        class="inline-flex items-center gap-1.5 text-sm font-medium"
        data-header-stage
        data-status="stage"
        ><StageGlyph :stage="stage" decorative />{{ stageLine
        }}<span v-if="hold || queue" class="font-normal text-muted-foreground"
          ><template v-if="hold"> · needs {{ hold }}</template
          ><template v-if="queue"> · {{ queue }}</template></span
        ></span
      >
      <StatusBadge v-if="archived" key="archived" tone="quiet">Archived</StatusBadge>
      <StatusBadge v-if="blocked" key="blocked" tone="error"
        ><HugeiconsIcon
          :icon="UnavailableIcon"
          data-icon="inline-start"
          aria-hidden="true"
        />Blocked</StatusBadge
      >
      <DeliveryStatus v-if="card" :card="card" announce />
      <span v-if="pull" class="inline-flex flex-wrap items-center gap-2 text-sm" data-status="pull"
        ><a
          :href="pull.url"
          class="inline-flex items-center gap-1 underline underline-offset-4"
          target="_blank"
          rel="noopener noreferrer"
          ><HugeiconsIcon
            :icon="GitPullRequestIcon"
            class="size-3.5 shrink-0"
            aria-hidden="true"
          />#{{ pullNumber }}</a
        ><StatusBadge :state="pull.state" /><span
          v-if="pull.ci && pull.ci !== 'none'"
          :class="{ 'text-destructive': pull.ci === 'failed' }"
          >CI {{ pull.ci }}</span
        ><span v-if="pull.review" class="text-muted-foreground">review {{ pull.review }}</span
        ><PullSize :pull="pull"
      /></span>
    </div>
    <Alert v-if="idle" key="idle" role="note">
      <AlertTitle>No agent is running or queued.</AlertTitle>
      <AlertDescription>
        <span>{{ view.halted || 'No current queue decision is recorded.' }}</span>
        <span v-if="lastEvent" class="line-clamp-2 wrap-anywhere">
          Last activity · {{ lastEvent.sentence }}
        </span>
        <span class="flex flex-wrap gap-x-4 gap-y-2">
          <a href="#agent-heading" class="underline underline-offset-4">View agent options</a>
          <a v-if="lastEvent" href="#activity-heading" class="underline underline-offset-4">
            View activity
          </a>
        </span>
      </AlertDescription>
    </Alert>
    <a
      v-if="card?.open_questions && view.questions.some((question) => !question.answer)"
      href="#questions-heading"
      class="justify-self-start text-sm underline underline-offset-4"
      >View open questions</a
    >
    <template
      v-if="
        card &&
        !card.runs.length &&
        !card.holder &&
        (card.queue || card.links?.open_blockers.length)
      "
    >
      <p v-if="card.links?.open_blockers.length" class="text-muted-foreground text-sm">
        Waiting for {{ card.links.open_blockers.join(', ') }} to land.
      </p>
      <p
        v-else-if="card.queue_reason === 'waiting_for_capacity'"
        class="text-muted-foreground text-sm"
      >
        Waiting for a slot. The scheduler retries automatically when capacity is available.
      </p>
      <p v-if="card.queue_decided_at" class="text-muted-foreground text-sm">
        Queue decision recorded
        <time :datetime="card.queue_decided_at">{{
          new Date(card.queue_decided_at).toLocaleString()
        }}</time>
      </p>
      <SchedulerPass />
    </template>
    <p
      v-if="card"
      class="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm text-muted-foreground"
    >
      <span class="tabular-nums" data-status="time"
        ><template v-for="(t, index) in times" :key="t.column"
          ><template v-if="index"> · </template
          ><span class="whitespace-nowrap"
            >{{ STAGE_LABELS[t.column] }} {{ t.text }}</span
          ></template
        ></span
      >
      <span v-if="conflict && !conflict.with" data-status="conflict">No conflict found</span>
      <a v-if="view.runs.length" href="#agent-heading" class="underline underline-offset-4"
        >Run details</a
      >
      <a v-if="view.check_log" href="#checklist-heading" class="underline underline-offset-4"
        >Check log</a
      >
    </p>
    <Alert v-if="failure" key="failure" variant="destructive" data-status="failure">
      <AlertDescription class="wrap-anywhere">{{ failure }}</AlertDescription>
      <AlertAction>
        <!-- Short, as the Alert keeps a narrow place for its action; its text says what failed. -->
        <Button
          type="button"
          variant="outline"
          size="sm"
          :aria-label="`Retry ${failed}`"
          :disabled="busy"
          @click="send(failed, {})"
          >Retry</Button
        >
      </AlertAction>
    </Alert>
    <Alert v-if="conflict?.with" key="conflict" variant="destructive" data-status="conflict">
      <AlertTitle>Merge conflict</AlertTitle>
      <AlertDescription class="wrap-anywhere"
        >Conflicts with {{ conflict.with }} in {{ conflict.files }}</AlertDescription
      >
    </Alert>
    <section v-if="view.merge_receipt" class="grid gap-3 rounded-xl bg-muted/40 p-4">
      <h3 class="text-sm font-medium">Merge evidence</h3>
      <dl
        aria-label="Merge evidence"
        class="grid grid-cols-2 gap-x-4 gap-y-3 text-sm md:grid-cols-4"
      >
        <div v-for="(sha, label) in view.merge_receipt" :key="label" class="grid min-w-0 gap-1">
          <dt class="capitalize text-muted-foreground">{{ label }}</dt>
          <dd>
            <code :title="sha">{{ sha?.slice(0, 8) }}</code>
          </dd>
        </div>
      </dl>
    </section>
    <p v-if="previousReview && pull" class="text-sm text-muted-foreground">
      The last passing review covered {{ previousReview.slice(0, 8) }}. The current commit
      {{ pull.head.slice(0, 8) }} needs a new review.
    </p>
    <div v-if="mergeItems.length" class="flex flex-wrap items-end gap-3" data-status="merge">
      <ul class="grid gap-1 text-sm" aria-label="What the merge waits on">
        <li
          v-for="item in mergeItems"
          :key="item.text"
          :data-done="String(item.done)"
          class="flex items-center gap-2"
          :class="item.done ? '' : 'text-muted-foreground'"
        >
          <HugeiconsIcon
            v-if="item.done"
            :icon="Tick02Icon"
            class="size-3.5 shrink-0"
            aria-hidden="true"
          /><span
            v-else
            class="size-3.5 shrink-0 rounded-full border border-border"
            aria-hidden="true"
          />{{ item.text }}
        </li>
      </ul>
      <Button
        v-if="findingsUnavailable"
        type="button"
        variant="secondary"
        :disabled="findings.isFetching.value"
        @click="client.refetchQueries({ queryKey: findingsKey, exact: true })"
        >Retry review findings</Button
      >
      <code v-if="mergeReady && pull?.head" :title="pull.head" class="ml-auto self-center text-sm">
        {{ pull.head.slice(0, 8) }}
      </code>
      <Button
        v-if="mergeReady"
        key="merge"
        type="button"
        class="gap-1.5"
        :disabled="busy"
        @click="send('merge', { expected_head: card?.pull?.head })"
        ><HugeiconsIcon :icon="GitPullRequestIcon" data-icon="inline-start" aria-hidden="true" />{{
          previousReview ? 'Merge without a new review' : 'Merge'
        }}</Button
      >
    </div>
  </section>
</template>
