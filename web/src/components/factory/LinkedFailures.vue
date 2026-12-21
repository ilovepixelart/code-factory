<script setup lang="ts">
import { Empty, EmptyDescription, EmptyHeader } from '@/components/ui/empty'
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { ArrowRight01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Button } from '@/components/ui/button'
import { ask } from '../../lib/actions'
import { keys } from '../../lib/queryKeys'

interface Failure {
  repository: string
  scorer: string
  session_id: string
  at: string
  evidence: string
}

const { url, count } = defineProps<{ url: string; count: number }>()
const open = ref(false)
const { data, isFetching, isError, refetch } = useQuery({
  queryKey: computed(() => keys.linkedFailures(url)),
  enabled: open,
  gcTime: 0,
  staleTime: 0,
  retry: false,
  queryFn: ({ signal }) =>
    ask<Failure[]>(`/api/evals/improvement-failures?pull_url=${encodeURIComponent(url)}`, signal),
})
</script>

<template>
  <Collapsible v-model:open="open" class="text-sm">
    <CollapsibleTrigger
      class="group/failure flex items-center gap-1 rounded-sm text-left underline underline-offset-4 focus-visible:ring-2 focus-visible:ring-ring"
    >
      <HugeiconsIcon
        :icon="ArrowRight01Icon"
        aria-hidden="true"
        class="size-4 group-data-[state=open]/failure:rotate-90"
      />
      {{ count }} linked {{ count === 1 ? 'failure' : 'failures' }}
    </CollapsibleTrigger>
    <CollapsibleContent class="mt-2 grid gap-2 wrap-anywhere">
      <output v-if="isFetching" aria-label="Linked failures">Reading linked failures…</output>
      <div v-else-if="isError" role="alert">
        Could not load the linked failures.
        <Button type="button" variant="secondary" size="sm" @click="void refetch()"
          >Read again</Button
        >
      </div>
      <template v-else-if="data?.length">
        <p v-if="count > 50">Showing up to 50 most recent linked failures.</p>
        <ul class="divide-y">
          <li v-for="(failure, index) in data" :key="index" class="grid gap-1 py-2">
            <p>
              <strong>{{ failure.scorer }}</strong> · Answered no · {{ failure.repository }}
            </p>
            <p class="text-muted-foreground">{{ new Date(failure.at).toLocaleString() }}</p>
            <p>{{ failure.evidence || 'No evidence text recorded.' }}</p>
            <RouterLink
              v-if="/^[a-zA-Z0-9_-]{1,128}$/.test(failure.session_id)"
              class="underline underline-offset-4"
              :to="'/sessions/' + failure.session_id"
              >Open session</RouterLink
            >
          </li>
        </ul>
      </template>
      <Empty v-else
        ><EmptyHeader
          ><EmptyDescription>No linked evidence available.</EmptyDescription></EmptyHeader
        ></Empty
      >
    </CollapsibleContent>
  </Collapsible>
</template>
