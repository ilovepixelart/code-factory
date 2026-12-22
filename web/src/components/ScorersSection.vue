<script setup lang="ts">
import { useTicketLabel } from '@/lib/ticketLabel'
import { computed } from 'vue'
import SectionCard from './SectionCard.vue'
import { asked, rate, type Scorer } from '../lib/scorers'
import { ticketHref } from '../lib/ticket'
import {
  Table,
  TableBody,
  TableCaption,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { AMOUNT, FRAME, HEAD, STACKED, TEXT } from './data-table/look'

// The yes or no questions the judge asks of sampled sessions (CF-1303), each with how often it
// was asked and how often the answer was the wanted one, and the open ticket its failures filed.
// The repository is a column only while the scorers come from more than one.
const { scorers } = defineProps<{ scorers: Scorer[] }>()
const ticketLabel = useTicketLabel()
const several = computed(() => new Set(scorers.map((s) => s.repository)).size > 1)
const labels = {
  name: 'Name',
  repository: 'Repository',
  question: 'Question',
  asked: 'Asked, 30 days',
  week: 'Pass rate, 7 days',
  month: 'Pass rate, 30 days',
  ticket: 'Open ticket',
}
const figure = [AMOUNT.cell, STACKED.labelledCell]
</script>

<template>
  <SectionCard
    heading="scorers-heading"
    title="Scorers"
    :count="scorers.length"
    description="a pass rate is yes over yes and no"
  >
    <div :class="[FRAME, STACKED.frame]">
      <Table :class="[TEXT, STACKED.table]">
        <TableCaption class="sr-only">Scorers</TableCaption>
        <TableHeader :class="HEAD" class="max-md:sr-only">
          <TableRow>
            <TableHead scope="col">{{ labels.name }}</TableHead>
            <TableHead v-if="several" scope="col">{{ labels.repository }}</TableHead>
            <TableHead scope="col">{{ labels.question }}</TableHead>
            <TableHead scope="col" :class="AMOUNT.head">{{ labels.asked }}</TableHead>
            <TableHead scope="col" :class="AMOUNT.head">{{ labels.week }}</TableHead>
            <TableHead scope="col" :class="AMOUNT.head">{{ labels.month }}</TableHead>
            <TableHead scope="col">{{ labels.ticket }}</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody :class="STACKED.body">
          <TableRow
            v-for="s in scorers"
            :key="`${s.repository}/${s.name}`"
            :class="[STACKED.surface, STACKED.labelledRow]"
            data-scorer
          >
            <TableCell
              :class="STACKED.labelledCell"
              :data-column-label="labels.name"
              class="font-mono whitespace-nowrap font-medium"
              >{{ s.name }}</TableCell
            >
            <TableCell
              v-if="several"
              :class="STACKED.labelledCell"
              :data-column-label="labels.repository"
              class="whitespace-nowrap text-muted-foreground max-md:col-span-2"
              data-repository
              >{{ s.repository }}</TableCell
            >
            <TableCell
              :class="STACKED.labelledCell"
              :data-column-label="labels.question"
              class="whitespace-normal wrap-anywhere md:min-w-56 max-md:col-span-2"
              >{{ s.question }}</TableCell
            >
            <TableCell :class="figure" :data-column-label="labels.asked" data-asked>{{
              asked(s.month)
            }}</TableCell>
            <TableCell :class="figure" :data-column-label="labels.week" data-week>{{
              rate(s.week)
            }}</TableCell>
            <TableCell :class="figure" :data-column-label="labels.month" data-month>{{
              rate(s.month)
            }}</TableCell>
            <TableCell
              :class="STACKED.labelledCell"
              :data-column-label="labels.ticket"
              class="whitespace-nowrap"
            >
              <RouterLink
                v-if="s.ticket"
                :to="ticketHref(s.repository, s.ticket)"
                class="font-mono hover:underline"
                >{{ ticketLabel(s.repository, s.ticket) }}</RouterLink
              >
              <span v-else class="text-muted-foreground">none</span>
            </TableCell>
          </TableRow>
        </TableBody>
      </Table>
    </div>
  </SectionCard>
</template>
