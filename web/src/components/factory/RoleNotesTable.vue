<script setup lang="ts">
import { Progress } from '@/components/ui/progress'
import { share, type RoleNoteOutcome } from '../../lib/factory'
import SectionCard from '../SectionCard.vue'
import DataTable from '../data-table/DataTable.vue'
import type { DataTableColumn } from '../data-table/features'
import { NUMBER } from '../data-table/look'

const { rows } = defineProps<{ rows: RoleNoteOutcome[] }>()
const columns: DataTableColumn<RoleNoteOutcome>[] = [
  { accessorKey: 'role', header: 'Role' },
  { accessorKey: 'notes', header: 'Notes', meta: NUMBER },
  { accessorKey: 'fixed', header: 'Linked to a fix', meta: NUMBER },
  {
    id: 'share',
    accessorFn: (row) => row.fixed / row.notes,
    header: 'Share linked to a fix',
    meta: NUMBER,
  },
]
</script>

<template>
  <SectionCard
    heading="role-notes-heading"
    title="Review role notes"
    :count="rows.length"
    show-description
    description="Notes posted in this range. A note counts as linked to a fix when its finding is marked fixed."
  >
    <DataTable
      :columns="columns"
      :data="rows"
      :row-id="(row: RoleNoteOutcome) => row.role"
      caption="Review role notes linked to fixes"
      prefix="role_notes_"
      stacked="labelled"
    >
      <template #cell-share="{ row }">
        <div class="flex items-center justify-end gap-3 tabular-nums">
          <Progress
            v-if="row.notes > 0"
            aria-hidden="true"
            :model-value="(100 * row.fixed) / row.notes"
            class="w-24 hidden lg:flex [&>[data-slot=progress-indicator]]:bg-chart-1"
          />
          <span class="min-w-14 text-right">{{ share(row.fixed, row.notes) }}</span>
        </div>
      </template>
    </DataTable>
  </SectionCard>
</template>
