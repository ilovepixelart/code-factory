<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Analytics01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'
import DisclosureButton from '@/components/DisclosureButton.vue'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { useTicketLabel } from '@/lib/ticketLabel'
import { flowReport } from '../../lib/flowReports'
import type { RangeKey } from '../../lib/analytics'
import { cost, count, dur } from '../../lib/format'
import { refusalText } from '../../lib/notice'
import TicketHoverCard from '../TicketHoverCard.vue'
import SectionCard from '../SectionCard.vue'
import DataTable from '../data-table/DataTable.vue'
import type { DataTableColumn } from '../data-table/features'
import { NUMBER } from '../data-table/look'

interface Counts {
  attempts: number
  pending: number
  unsuccessful_runs: number
  missing_evidence: number
  median_gap_seconds: number | null
  timed: number
  median_seconds: number | null
  p95_seconds: number | null
  recovered: number
  owner_input: number
  recovered_without_input: number
  cost: number
  estimated: boolean
  cost_missing: number
  tokens: number
  tokens_missing: number
}
interface Incident {
  ticket: string
  repository: string
  stage: string
  run: string
  previous_run: string
  started: number
  gap_seconds: number
  duration_seconds: number | null
  finding: string
}
interface Report {
  recent_failures: Incident[]
  total: Counts
  by_agent: Record<'same' | 'switched' | 'remote', Counts>
  by_stage: Record<'spec' | 'build' | 'review', Counts>
}
type Row = Counts & { group: string }
const props = defineProps<{ range: RangeKey }>()
const ticketLabel = useTicketLabel()
const grouping = ref<string | number>('agent')
const { data, error, isPending } = useQuery(
  computed(() => flowReport<Report>('recoveries', props.range)),
)
const settled = computed(() =>
  data.value ? data.value.total.attempts - data.value.total.pending : 0,
)
const rows = computed<Row[]>(() => {
  if (!data.value) return []
  const { by_agent: agents, by_stage: stage } = data.value
  return grouping.value === 'stage'
    ? [
        { group: 'Spec', ...stage.spec },
        { group: 'Build', ...stage.build },
        { group: 'Review', ...stage.review },
      ]
    : [
        { group: 'Same agent', ...agents.same },
        { group: 'Different agent', ...agents.switched },
        { group: 'Another factory', ...agents.remote },
      ]
})
const columns: DataTableColumn<Row>[] = [
  { accessorKey: 'group', header: 'Retry group' },
  { accessorKey: 'recovered', header: 'Recovered', meta: NUMBER },
  { accessorKey: 'pending', header: 'Pending', meta: NUMBER },
  { accessorKey: 'owner_input', header: 'Owner input', meta: NUMBER },
  { accessorKey: 'median_seconds', header: 'Median', meta: NUMBER },
  { accessorKey: 'p95_seconds', header: 'p95', meta: NUMBER },
  { accessorKey: 'tokens', header: 'Tokens', meta: NUMBER },
  { accessorKey: 'cost', header: 'Cost', meta: NUMBER },
]
function usage(value: string, missing: number, attempts: number) {
  if (!attempts || missing === attempts) return '-'
  return missing ? `${value} (partial)` : value
}
</script>

<template>
  <SectionCard
    heading="recovery-heading"
    title="Automatic retries"
    :count="data?.total.attempts ?? null"
    :empty="data?.total.attempts === 0 && !error"
  >
    <template #empty>
      <Empty
        ><EmptyHeader>
          <EmptyMedia variant="icon"
            ><HugeiconsIcon :icon="Analytics01Icon" aria-hidden="true"
          /></EmptyMedia>
          <EmptyTitle>No linked retries in this range</EmptyTitle>
          <EmptyDescription>Only retries linked to a previous run appear here.</EmptyDescription>
        </EmptyHeader></Empty
      >
    </template>
    <div class="flex min-w-0 flex-col gap-3 text-sm">
      <p v-if="error" role="alert">{{ refusalText(error) }}</p>
      <p v-else-if="isPending">Reading recovery results…</p>
      <template v-else-if="data?.total.attempts">
        <p v-if="data.total.pending === data.total.attempts">All retries are still pending.</p>
        <p v-else>
          {{ data.total.recovered }} of {{ settled }} settled retries recovered.
          {{ data.total.recovered_without_input }} recovered without recorded owner input.
        </p>
        <dl
          v-if="data.total.pending < data.total.attempts"
          class="grid grid-cols-2 gap-4 rounded-xl bg-card ring-1 ring-foreground/10 p-4 tabular-nums md:grid-cols-3 xl:grid-cols-6"
        >
          <div>
            <dt class="text-muted-foreground">Recovery rate</dt>
            <dd class="text-lg font-semibold">
              {{ Math.round((100 * data.total.recovered) / settled) }}%
            </dd>
          </div>
          <div>
            <dt class="text-muted-foreground">Median retry time</dt>
            <dd class="text-lg font-semibold">{{ dur(data.total.median_seconds) || '-' }}</dd>
          </div>
          <div>
            <dt class="text-muted-foreground">p95 retry time</dt>
            <dd class="text-lg font-semibold">{{ dur(data.total.p95_seconds) || '-' }}</dd>
          </div>
          <div>
            <dt class="text-muted-foreground">Retry cost</dt>
            <dd class="text-lg font-semibold">
              {{
                usage(
                  cost(data.total.cost, data.total.estimated),
                  data.total.cost_missing,
                  data.total.attempts,
                )
              }}
            </dd>
          </div>
          <div>
            <dt class="text-muted-foreground">Unsuccessful runs</dt>
            <dd class="text-lg font-semibold">{{ data.total.unsuccessful_runs }}</dd>
          </div>
          <div>
            <dt class="text-muted-foreground">Missing evidence</dt>
            <dd class="text-lg font-semibold">{{ data.total.missing_evidence }}</dd>
          </div>
        </dl>
        <p v-if="data.total.pending < data.total.attempts" class="text-muted-foreground">
          Timings cover {{ data.total.timed }} of {{ settled }} settled retries, including failures.
          Queue time is excluded.
          <template v-if="typeof data.total.median_gap_seconds === 'number'">
            Median gap between attempts {{ dur(data.total.median_gap_seconds) }}, including any time
            waiting for input.
          </template>
        </p>
        <p class="text-muted-foreground">
          Retry usage ·
          {{ usage(count(data.total.tokens), data.total.tokens_missing, data.total.attempts) }}
          tokens
          <template v-if="!settled">
            ·
            {{
              usage(
                cost(data.total.cost, data.total.estimated),
                data.total.cost_missing,
                data.total.attempts,
              )
            }}</template
          >
        </p>
        <Tabs v-model="grouping">
          <TabsList aria-label="Compare retries by">
            <TabsTrigger value="agent">By agent</TabsTrigger>
            <TabsTrigger value="stage">By stage</TabsTrigger>
          </TabsList>
        </Tabs>
        <DataTable
          stacked="labelled"
          :columns="columns"
          :data="rows"
          :row-id="(row: Row) => row.group"
          caption="Recovery results"
          prefix="recovery_"
        >
          <template #cell-recovered="{ row }">{{
            row.attempts > row.pending ? row.recovered + ' of ' + (row.attempts - row.pending) : '-'
          }}</template>
          <template #cell-median_seconds="{ row }">{{ dur(row.median_seconds) || '-' }}</template>
          <template #cell-p95_seconds="{ row }">{{ dur(row.p95_seconds) || '-' }}</template>
          <template #cell-tokens="{ row }">{{
            usage(count(row.tokens), row.tokens_missing, row.attempts)
          }}</template>
          <template #cell-cost="{ row }">{{
            usage(cost(row.cost, row.estimated), row.cost_missing, row.attempts)
          }}</template>
        </DataTable>
        <Collapsible v-if="data.recent_failures?.length">
          <DisclosureButton variant="outline" size="sm"
            >Recent failed retries ({{ data.recent_failures.length }})</DisclosureButton
          >
          <CollapsibleContent class="mt-2 rounded-lg border px-3 py-2">
            <ol class="divide-y">
              <li
                v-for="item in data.recent_failures"
                :key="item.run"
                class="flex flex-col gap-1 py-3"
              >
                <div class="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                  <TicketHoverCard
                    :repository="item.repository"
                    :ticket="item.ticket"
                    class="font-medium underline"
                    >{{ ticketLabel(item.repository, item.ticket) }}</TicketHoverCard
                  >
                  <span class="capitalize">{{ item.stage }}</span>
                  <span>{{ item.finding }}</span>
                </div>
                <p class="text-muted-foreground">
                  {{ new Date(item.started * 1000).toLocaleString() }} · Gap
                  {{ dur(item.gap_seconds) }} · Run {{ dur(item.duration_seconds) || 'unknown' }}
                </p>
                <p class="text-muted-foreground flex flex-wrap gap-x-3">
                  <span>Previous run {{ item.previous_run }}</span>
                  <span>Retry {{ item.run }}</span>
                </p>
              </li>
            </ol>
            <p class="text-muted-foreground">
              Up to ten recent attempts. A later attempt may already have succeeded.
            </p>
          </CollapsibleContent>
        </Collapsible>
        <p class="text-muted-foreground">
          Recovery means a saved Spec document or commit, a verified Build change, or a submitted
          Review verdict. Missing evidence means a clean exit without that result. Owner input
          counts retries with recorded edits, comments, messages or answers. Groups may differ in
          difficulty.
        </p>
      </template>
    </div>
  </SectionCard>
</template>
