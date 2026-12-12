<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Analytics01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { ask } from '../../lib/actions'
import type { RangeKey } from '../../lib/analytics'
import { cost, count } from '../../lib/format'
import { refusalText } from '../../lib/notice'
import SectionCard from '../SectionCard.vue'
import DataTable from '../data-table/DataTable.vue'
import type { DataTableColumn } from '../data-table/features'
import { NUMBER } from '../data-table/look'

interface Counts {
  attempts: number
  pending: number
  recovered: number
  owner_input: number
  recovered_without_input: number
  cost: number
  estimated: boolean
  cost_missing: number
  tokens: number
  tokens_missing: number
}
interface Report {
  total: Counts
  by_agent: Record<'same' | 'switched' | 'remote', Counts>
  by_stage: Record<'spec' | 'build' | 'review', Counts>
}
type Row = Counts & { group: string }
const props = defineProps<{ range: RangeKey }>()
const expanded = ref(false)
const stages = ref(false)
const { data, error, isPending } = useQuery({
  queryKey: computed(() => ['recoveries', props.range]),
  queryFn: ({ signal }) => ask<Report>(`/api/recoveries?range=${props.range}`, signal),
  enabled: expanded,
})
const rows = computed<Row[]>(() => {
  if (!data.value) return []
  const { by_agent: agents, by_stage: stage } = data.value
  return stages.value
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
    :empty="expanded && data?.total.attempts === 0 && !error"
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
    <Collapsible v-model:open="expanded">
      <CollapsibleTrigger as-child>
        <Button variant="outline" size="sm">{{
          expanded ? 'Hide recovery results' : 'Show recovery results'
        }}</Button>
      </CollapsibleTrigger>
      <CollapsibleContent class="mt-3 flex min-w-0 flex-col gap-3 text-sm">
        <p v-if="error" role="alert">{{ refusalText(error) }}</p>
        <p v-else-if="isPending">Reading recovery results…</p>
        <template v-else-if="data?.total.attempts">
          <p v-if="data.total.pending === data.total.attempts">All retries are still pending.</p>
          <p v-else>
            {{ data.total.recovered }} of {{ data.total.attempts - data.total.pending }} settled
            retries recovered. {{ data.total.recovered_without_input }} recovered without recorded
            owner input.
          </p>
          <p class="text-muted-foreground">
            Retry usage ·
            {{ usage(count(data.total.tokens), data.total.tokens_missing, data.total.attempts) }}
            tokens ·
            {{
              usage(
                cost(data.total.cost, data.total.estimated),
                data.total.cost_missing,
                data.total.attempts,
              )
            }}
          </p>
          <Button
            type="button"
            class="self-start"
            variant="outline"
            size="sm"
            @click="stages = !stages"
            >{{ stages ? 'Compare agents' : 'Compare stages' }}</Button
          >
          <DataTable
            :columns="columns"
            :data="rows"
            :row-id="(row: Row) => row.group"
            caption="Recovery results"
            prefix="recovery_"
          >
            <template #cell-recovered="{ row }">{{
              row.attempts > row.pending
                ? row.recovered + ' of ' + (row.attempts - row.pending)
                : '-'
            }}</template>
            <template #cell-tokens="{ row }">{{
              usage(count(row.tokens), row.tokens_missing, row.attempts)
            }}</template>
            <template #cell-cost="{ row }">{{
              usage(cost(row.cost, row.estimated), row.cost_missing, row.attempts)
            }}</template>
          </DataTable>
          <p class="text-muted-foreground">
            Recovery means a saved Spec document or commit, a verified Build change, or a submitted
            Review verdict. Owner input counts retries with recorded edits, comments, messages or
            answers. Groups may differ in difficulty.
          </p>
        </template>
      </CollapsibleContent>
    </Collapsible>
  </SectionCard>
</template>
