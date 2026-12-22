<script setup lang="ts">
import { useTicketLabel } from '@/lib/ticketLabel'
import { computed, ref, watch } from 'vue'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel, FieldError } from '@/components/ui/field'
import { Select, SelectItem } from '@/components/ui/select'
import { Input } from '@/components/ui/input'
import { Analytics01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Empty, EmptyMedia, EmptyHeader, EmptyTitle, EmptyDescription } from '@/components/ui/empty'
import { act, ask } from '../../lib/actions'
import { refusalText } from '../../lib/notice'
import { keepPreviousData, useQuery } from '@tanstack/vue-query'
import { keys } from '../../lib/queryKeys'
import SectionCard from '../SectionCard.vue'
import DataTable from '../data-table/DataTable.vue'
import type { DataTableColumn } from '../data-table/features'

interface Outcome {
  ticket: string
  repository: string
  pull_url: string
  merged_at: number
  interventions: number | null
  escaped_defects: number | null
  fixes: number | null
  owner_minutes: number | null
  run_usd: number | null
}

const props = defineProps<{ start: number; end: number }>()
const iso = (seconds: number) => new Date(seconds * 1000).toISOString()
const path = computed(() => `/api/factory/outcomes?from=${iso(props.start)}&to=${iso(props.end)}`)
const {
  data,
  error: readError,
  isFetching: busy,
  refetch: refresh,
} = useQuery({
  placeholderData: keepPreviousData,
  queryKey: computed(() => keys.factory(path.value, null)),
  queryFn: ({ signal, queryKey }) => ask<Outcome[]>(queryKey[1], signal),
})
const failed = computed(() => (readError.value ? refusalText(readError.value) : ''))
function monday(row: Outcome) {
  const day = new Date(row.merged_at * 1000)
  day.setUTCDate(day.getUTCDate() - ((day.getUTCDay() + 6) % 7))
  return day.toISOString().slice(0, 10)
}
function fraction(values: (number | null)[], positive = false) {
  const known = values.filter((v) => v !== null)
  return known.length
    ? [known.filter((v) => (positive ? v > 0 : v === 0)).length, known.length].join(' / ')
    : 'Unknown'
}
function median(values: (number | null)[]) {
  const sorted = values.filter((v) => v !== null).sort((a, b) => a - b)
  const middle = Math.floor(sorted.length / 2)
  const high = sorted[middle]
  if (high === undefined) return 'Unknown'
  return ((high + (sorted[Math.floor((sorted.length - 1) / 2)] ?? high)) / 2).toFixed(2)
}
const weeks = computed(() =>
  Object.entries(
    (data.value ?? []).reduce<Record<string, Outcome[]>>((groups, row) => {
      const key = monday(row)
      const rows = groups[key] ?? []
      rows.push(row)
      groups[key] = rows
      return groups
    }, {}),
  )
    .sort(([a], [b]) => b.localeCompare(a))
    .map(([week, rows]) => ({
      week,
      merged: rows.length,
      autonomous: fraction(rows.map((r) => r.interventions)),
      defects: fraction(
        rows.map((r) => r.escaped_defects),
        true,
      ),
      clean: fraction(rows.map((r) => r.fixes)),
      minutes: median(rows.map((r) => r.owner_minutes)),
      usd: median(rows.map((r) => r.run_usd)),
    })),
)
type Week = (typeof weeks.value)[number]
const columns: DataTableColumn<Week>[] = [
  { accessorKey: 'week', header: 'Week of (UTC)' },
  { accessorKey: 'merged', header: 'Merged' },
  { accessorKey: 'autonomous', header: 'No intervention' },
  { accessorKey: 'defects', header: 'With defects' },
  { accessorKey: 'clean', header: 'No repairs' },
  { accessorKey: 'minutes', header: 'Median minutes' },
  { accessorKey: 'usd', header: 'Median USD' },
]
const ticketLabel = useTicketLabel()
const selected = ref('')
const current = computed(() => data.value?.find((row) => row.pull_url === selected.value))
const interventions = ref<string | number>('')
const defects = ref<string | number>('')
const saving = ref(false)
const error = ref('')
const saved = ref(false)
watch(selected, () => {
  interventions.value = current.value?.interventions ?? ''
  defects.value = current.value?.escaped_defects ?? ''
  saved.value = false
  error.value = ''
})
async function save() {
  const row = current.value
  if (!row) return
  saving.value = true
  error.value = ''
  saved.value = false
  try {
    await act('PUT', `/api/factory/tickets/${encodeURIComponent(row.ticket)}/outcome`, {
      pull_url: row.pull_url,
      interventions: interventions.value === '' ? null : Number(interventions.value),
      escaped_defects: defects.value === '' ? null : Number(defects.value),
    })
    saved.value = true
    await refresh()
  } catch (reason) {
    error.value = refusalText(reason)
  } finally {
    saving.value = false
  }
}
</script>
<template>
  <SectionCard
    heading="weekly-heading"
    title="Weekly merge outcomes"
    :empty="!weeks.length && !busy && !failed"
    show-description
    description="Each fraction counts PRs among those assessed. Medians use recorded owner minutes and priced runs, including estimates. Weeks are clipped to the selected range."
  >
    <FieldError v-if="failed">{{ failed }}</FieldError>
    <Button v-if="failed" type="button" variant="outline" @click="void refresh()">Retry</Button>
    <output v-if="busy" aria-label="Weekly outcomes">Loading outcomes…</output>
    <template v-if="weeks.length">
      <DataTable
        :columns="columns"
        :data="weeks"
        :row-id="(row: Week) => row.week"
        caption="Weekly merge outcomes"
        prefix="weekly_"
        stacked="labelled"
      />
      <div class="grid gap-3 mt-4">
        <Field
          ><FieldLabel id="observed-pull-label" for="observed-pull"
            >Record a merge outcome</FieldLabel
          >
          <Select
            id="observed-pull"
            aria-labelledby="observed-pull-label"
            :model-value="selected"
            class="max-w-full"
            :disabled="saving"
            @update:model-value="selected = String($event)"
          >
            <SelectItem value="">Choose a merged PR</SelectItem>
            <SelectItem v-for="row in data" :key="row.pull_url" :value="row.pull_url"
              >{{ row.repository }} · {{ ticketLabel(row.repository, row.ticket) }} ·
              {{ row.pull_url }}</SelectItem
            >
          </Select></Field
        >
        <template v-if="current">
          <p class="text-sm text-muted-foreground">
            Use zero for none. Leave a count blank to mark it unassessed.
          </p>
          <div class="grid gap-3 sm:grid-cols-2" @input="saved = false">
            <Field
              ><FieldLabel id="interventions-label" for="interventions"
                >Owner interventions</FieldLabel
              ><Input
                id="interventions"
                v-model="interventions"
                aria-labelledby="interventions-label"
                type="number"
                min="0"
                step="1"
                :disabled="saving"
            /></Field>
            <Field
              ><FieldLabel id="defects-label" for="defects">Defects found after merge</FieldLabel
              ><Input
                id="defects"
                v-model="defects"
                aria-labelledby="defects-label"
                type="number"
                min="0"
                step="1"
                :disabled="saving"
            /></Field>
          </div>
          <FieldError v-if="error">{{ error }}</FieldError>
          <Button type="button" class="justify-self-start" :disabled="saving" @click="void save()"
            >Save outcome</Button
          >
          <output v-if="saved" aria-label="Save status">Outcome saved</output>
        </template>
      </div></template
    >
    <template #empty>
      <Empty>
        <EmptyHeader>
          <EmptyMedia variant="icon"
            ><HugeiconsIcon :icon="Analytics01Icon" aria-hidden="true"
          /></EmptyMedia>
          <EmptyTitle>No merged pull requests in this range</EmptyTitle>
          <EmptyDescription>Try a wider date range to see weekly outcomes.</EmptyDescription>
        </EmptyHeader>
      </Empty>
    </template>
  </SectionCard>
</template>
