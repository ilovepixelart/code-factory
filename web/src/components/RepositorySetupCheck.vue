<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { ask, post } from '../lib/actions'
import { Button } from '@/components/ui/button'
import { FieldError } from '@/components/ui/field'

const { repository } = defineProps<{ repository: string }>()
const path = computed(() => `/api/repositories/${encodeURIComponent(repository)}/setup-checks`)
interface Result {
  id: number
  commit: string
  state: 'queued' | 'running' | 'finished' | 'lost'
  verdict: string | null
  diagnostic: string
}
const run = ref<Result | null>(null)
const sending = ref(false)
const refusal = ref('')
const status = useQuery({
  queryKey: computed(() => ['setup-check', repository, run.value?.id]),
  enabled: computed(() => run.value !== null),
  queryFn: ({ signal }) => ask<Result>(`${path.value}/${String(run.value?.id)}`, signal),
  refetchInterval: (query) => {
    const state = query.state.data?.state
    return state === 'finished' || state === 'lost' ? false : 2000
  },
})
const result = computed(() => status.data.value ?? run.value)
const pending = computed(
  () => result.value?.state === 'running' || result.value?.state === 'queued',
)
async function verify(): Promise<void> {
  sending.value = true
  refusal.value = ''
  try {
    run.value = await post<Result>(path.value, {})
  } catch (error) {
    refusal.value = error instanceof Error ? error.message : String(error)
  } finally {
    sending.value = false
  }
}
</script>

<template>
  <div class="grid justify-items-start gap-2">
    <Button type="button" variant="secondary" :disabled="sending || pending" @click="verify()">
      Verify {{ repository }} checks
    </Button>
    <p v-if="result" role="status" class="text-muted-foreground text-sm">
      Default branch · <code>{{ result.commit.slice(0, 8) }}</code> ·
      {{ result.verdict ?? result.state }}
    </p>
    <FieldError v-if="refusal" key="start">{{ refusal }}</FieldError>
    <FieldError v-if="status.isError.value" key="read"
      >Could not read the check status. Retrying.</FieldError
    >
    <template v-if="result?.diagnostic">
      <p class="text-sm">
        Check the command and working directory in <code>.code-factory/config.toml</code>, then
        verify again.
      </p>
      <pre class="max-w-full overflow-auto whitespace-pre-wrap text-sm">{{
        result.diagnostic
      }}</pre>
    </template>
  </div>
</template>
