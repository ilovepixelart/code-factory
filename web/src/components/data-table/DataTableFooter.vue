<script setup lang="ts">
import { computed } from 'vue'
import PageNav from '../PageNav.vue'
import { lastPage } from '../../lib/paging'

const { chosen, rows, pages, prefix } = defineProps<{
  /** The chosen rows of the table, or null when its rows cannot be chosen. */
  chosen: number | null
  /** The rows the table holds, its filter applied. */
  rows: number
  /** The table's pages, or null when it does not page. */
  pages: { label: string; total: number; page: number; size: number; fallback: number } | null
  prefix: string
}>()

const last = computed(() => (pages ? lastPage(pages.total, pages.size) : 1))
const paging = computed(() => Boolean(pages && (last.value > 1 || pages.page > 1)))
</script>

<template>
  <div
    v-if="chosen !== null || paging"
    data-slot="data-table-footer"
    class="flex flex-wrap items-center justify-between gap-2"
  >
    <p
      v-if="chosen !== null"
      aria-live="polite"
      aria-atomic="true"
      class="text-sm text-muted-foreground tabular-nums"
    >
      {{ chosen }} of {{ rows }} {{ rows === 1 ? 'row' : 'rows' }} selected
    </p>
    <PageNav v-if="pages && paging" v-bind="pages" :prefix="prefix" class="mt-0 grow" />
  </div>
</template>
