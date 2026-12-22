<script setup lang="ts">
import { computed, shallowRef } from 'vue'
import { useRoute } from 'vue-router'
import { Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import SectionCard from '../SectionCard.vue'
import { branchList } from '../../lib/shipped'
import type { Flow } from '../../lib/metrics'
import EvidenceLink from './EvidenceLink.vue'
import DataTable from '../data-table/DataTable.vue'
import type { DataTableColumn } from '../data-table/features'
import { STAGE_LABELS } from '../../lib/board'
import { span } from '../../lib/format'
import { useTicketLabel } from '../../lib/ticketLabel'
import TicketHoverCard from '../TicketHoverCard.vue'
import { NUMBER } from '../data-table/look'

const { flow } = defineProps<{ flow: Flow }>()
const ticketLabel = useTicketLabel()
const route = useRoute()
const others = computed(() => flow.other_in_flight ?? [])
const browsing = computed(
  () => others.value.length > 0 && (!flow.stuck.length || route.query.work === 'flight'),
)
const title = computed(() => (browsing.value ? 'In flight' : 'Stuck'))
const shown = shallowRef<number | null>(null)
const available = computed(() => (browsing.value ? [...flow.stuck, ...others.value] : flow.stuck))
const total = computed(() => {
  const count = available.value.length
  return shown.value !== null && shown.value < count
    ? `${String(shown.value)} of ${String(count)}`
    : count
})
const description = computed(() => {
  const limit = span(flow.stuck_after)
  const basis =
    flow.lead.count < 5
      ? 'The limit adjusts after 5 measured merges.'
      : 'The limit is the 85th percentile from filing to merge, at least one hour.'
  const lines = [`Build and Review tickets are stuck after ${limit} on a branch. ${basis}`]
  if (flow.unknown_branch_ages)
    lines.push(
      `Unknown branch age for ${String(flow.unknown_branch_ages)} of ${String(flow.in_flight)} tickets, excluded from Stuck.`,
    )
  if (browsing.value && available.value.length < flow.in_flight)
    lines.push(
      `Showing ${String(available.value.length)} of ${String(flow.in_flight)} tickets, including every stuck ticket. Filters apply to this sample.`,
    )
  return lines.join(' ')
})
const overdue = (age: number | null): boolean => age !== null && age > 2 * flow.stuck_after
type BranchRow = Flow['stuck'][number] & { label: string }
const rows = computed<BranchRow[]>(() =>
  available.value.map((t) => ({ ...t, label: ticketLabel(t.repository, t.id) })),
)
const BRANCH_COLUMNS: DataTableColumn<BranchRow>[] = [
  {
    id: 'ticket',
    accessorFn: (t) => `${t.id} ${t.label} ${t.title}`,
    header: 'Ticket',
    meta: { cell: 'min-w-56 whitespace-normal' },
  },
  {
    id: 'stage',
    accessorFn: (t) => STAGE_LABELS[t.stage],
    header: 'Stage',
    meta: { cell: 'whitespace-nowrap' },
  },
  { id: 'age', accessorFn: (t) => t.age ?? -1, header: 'On its branch', meta: NUMBER },
  {
    id: 'needs',
    header: 'Needs',
    enableSorting: false,
    meta: { cell: 'whitespace-normal wrap-anywhere text-muted-foreground' },
  },
]
// Needs is a column only while a listed ticket records one: a column of blanks is noise.
const columns = computed(() =>
  available.value.some((t) => t.needs)
    ? BRANCH_COLUMNS
    : BRANCH_COLUMNS.filter((c) => c.id !== 'needs'),
)
</script>

<template>
  <SectionCard
    heading="stuck-heading"
    show-description
    :title="title"
    :count="total"
    :description="description"
    :empty="!rows.length"
  >
    <template #action>
      <EvidenceLink
        v-if="others.length && flow.stuck.length"
        :to="branchList(route.query, !browsing)"
        heading="stuck-heading"
        class="text-sm"
      >
        {{ browsing ? 'Show stuck only' : `View in flight (${String(flow.in_flight)})` }}
      </EvidenceLink>
    </template>
    <template #empty
      ><Empty
        ><EmptyHeader
          ><EmptyMedia variant="icon"
            ><HugeiconsIcon :icon="Tick02Icon" aria-hidden="true" /></EmptyMedia
          ><EmptyTitle>{{ `Nothing on a branch longer than ${span(flow.stuck_after)}` }}</EmptyTitle
          ><EmptyDescription
            >Tickets appear here when they pass the branch age threshold.</EmptyDescription
          ></EmptyHeader
        ></Empty
      ></template
    >
    <DataTable
      v-if="rows.length"
      stacked="labelled"
      :columns="columns"
      :data="rows"
      :row-id="(t: BranchRow) => `${t.repository}/${t.id}`"
      :caption="title"
      prefix="stuck_"
      :paged="{ label: browsing ? 'tickets in flight' : 'stuck tickets', fallback: 10 }"
      :filter="{
        column: 'ticket',
        label: browsing ? 'Filter tickets in flight' : 'Filter stuck tickets',
        placeholder: 'Filter by ticket or title',
        none: browsing ? 'ticket in flight' : 'stuck ticket',
      }"
      @shown="shown = $event"
    >
      <template #cell-ticket="{ row: t }">
        <TicketHoverCard
          :repository="t.repository"
          :ticket="t.id"
          class="underline decoration-muted-foreground/50 underline-offset-4 wrap-anywhere"
          ><span class="font-mono text-muted-foreground">{{ t.label }}&nbsp;</span
          ><span class="font-medium">{{ t.title }}</span></TicketHoverCard
        >
      </template>
      <template #cell-age="{ row: t }"
        ><span :class="overdue(t.age) ? 'text-destructive' : 'text-muted-foreground'"
          >{{ t.age === null ? 'unknown' : span(t.age)
          }}<template v-if="browsing && t.age !== null && t.age > flow.stuck_after">
            · stuck</template
          ></span
        ></template
      >
      <template #cell-needs="{ row: t }">{{ t.needs }}</template>
    </DataTable>
  </SectionCard>
</template>
