<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Analytics01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { flowReport } from '../../lib/flowReports'
import type { RangeKey } from '../../lib/analytics'
import { span } from '../../lib/format'
import { refusalText } from '../../lib/notice'
import SectionCard from '../SectionCard.vue'

interface Wait {
  answered: number
  median_seconds: number | null
}

const props = defineProps<{ range: RangeKey }>()
const { data, error, isPending } = useQuery(
  computed(() => flowReport<Wait>('question-wait', props.range)),
)
</script>

<template>
  <SectionCard
    heading="question-wait-heading"
    title="Question response time"
    :empty="data?.answered === 0 && !error"
  >
    <template #empty>
      <Empty>
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <HugeiconsIcon :icon="Analytics01Icon" aria-hidden="true" />
          </EmptyMedia>
          <EmptyTitle>No first answers in this range</EmptyTitle>
          <EmptyDescription
            >Response time is measured from the question to its first answer.</EmptyDescription
          >
        </EmptyHeader>
      </Empty>
    </template>
    <div class="flex min-w-0 flex-col gap-3 text-sm">
      <p v-if="error" role="alert">{{ refusalText(error) }}</p>
      <p v-else-if="isPending">Reading response times…</p>
      <p v-else-if="data && data.median_seconds !== null">
        Median first response took
        <strong class="tabular-nums">{{ span(data.median_seconds) }}</strong> across
        {{ data.answered }} answered questions.
      </p>
    </div>
  </SectionCard>
</template>
