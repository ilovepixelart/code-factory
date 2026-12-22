<script setup lang="ts">
import StatusBadge from '../components/StatusBadge.vue'
import SectionCard from '../components/SectionCard.vue'
import { Analytics01Icon, Wrench01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { computed } from 'vue'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { Button } from '@/components/ui/button'
import { useInfiniteQuery, useQueryClient } from '@tanstack/vue-query'
import { readAgain } from '../lib/queries'
import { ask } from '../lib/actions'
import { IMPROVEMENTS_PATH, keys } from '../lib/queryKeys'
import { refusalText } from '../lib/notice'
import AnalyticsFrame from '../components/AnalyticsFrame.vue'
import ImprovementList from '../components/factory/ImprovementList.vue'
import type { Improvements } from '../lib/factory'
interface Page extends Improvements {
  next_cursor: string | null
}

const client = useQueryClient()
const queryKey = keys.factory(IMPROVEMENTS_PATH, null)
const query = useInfiniteQuery({
  queryKey,
  initialPageParam: null as string | null,
  queryFn: ({ pageParam, signal }) => {
    const params = new URLSearchParams({ limit: '20' })
    if (pageParam) params.set('cursor', pageParam)
    return ask<Page>(IMPROVEMENTS_PATH + '?' + params.toString(), signal)
  },
  getNextPageParam: (page) => page.next_cursor ?? undefined,
})
const improvements = computed(() =>
  query.data.value
    ? {
        available: query.data.value.pages[0]?.available,
        items: query.data.value.pages.flatMap((page) => page.items),
      }
    : null,
)
const states = computed(() => {
  const counts = new Map<string, number>()
  for (const item of improvements.value?.items ?? []) {
    counts.set(item.state, (counts.get(item.state) ?? 0) + 1)
  }
  return counts
})
const now = computed(() => (improvements.value ? Math.floor(Date.now() / 1000) : 0))
</script>

<template>
  <AnalyticsFrame
    page="/analytics/self-improvement"
    what="the self-improvement pull requests"
    :ready="improvements !== null"
    :failed="query.error.value ? refusalText(query.error.value) : ''"
    :busy="query.isFetching.value"
    @retry="void readAgain(client, queryKey, query)"
  >
    <SectionCard
      v-if="improvements?.available"
      key="available"
      heading="improvements-heading"
      title="Pull requests"
      description="Pull requests opened in response to scorer failures. Each link opens the proposed fix."
      show-description
      :count="improvements.items.length"
      :empty="improvements.items.length === 0"
    >
      <template v-if="improvements.items.length > 1" #toolbar>
        <div class="flex flex-wrap items-center gap-4 text-sm">
          <span class="text-muted-foreground">PRs shown</span>
          <div
            v-for="[state, total] in states"
            :key="state"
            class="flex items-center gap-2 font-medium tabular-nums"
          >
            <StatusBadge :state="state" /> {{ total }}
          </div>
        </div>
      </template>
      <template #empty
        ><Empty>
          <EmptyHeader>
            <EmptyMedia variant="icon"
              ><HugeiconsIcon :icon="Analytics01Icon" aria-hidden="true"
            /></EmptyMedia>
            <EmptyTitle>No self-improvement pull requests yet</EmptyTitle>
            <EmptyDescription
              >Pull requests proposing fixes for scorer failures appear here.</EmptyDescription
            >
          </EmptyHeader>
        </Empty></template
      >
      <div v-if="improvements.items.length" class="grid gap-4">
        <ImprovementList :items="improvements.items" :now="now" />
        <Button
          v-if="query.hasNextPage.value"
          type="button"
          :disabled="query.isFetching.value"
          variant="secondary"
          @click="void query.fetchNextPage()"
          >Load more pull requests</Button
        >
      </div>
    </SectionCard>
    <SectionCard
      v-else-if="improvements"
      key="unavailable"
      heading="improvements-heading"
      title="Pull requests"
      empty
    >
      <template #empty>
        <Empty>
          <EmptyHeader>
            <EmptyMedia variant="icon"
              ><HugeiconsIcon :icon="Wrench01Icon" aria-hidden="true"
            /></EmptyMedia>
            <EmptyTitle>Self-improvement is not available yet</EmptyTitle>
            <EmptyDescription
              >Self-improvement groups scorer failures into one proposal pull
              request.</EmptyDescription
            >
          </EmptyHeader>
        </Empty>
      </template>
    </SectionCard>
  </AnalyticsFrame>
</template>
