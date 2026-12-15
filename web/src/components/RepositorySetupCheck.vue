<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { ask, post } from '../lib/actions'
import { Button } from '@/components/ui/button'
import { Empty, EmptyDescription, EmptyHeader } from '@/components/ui/empty'
import { FieldError } from '@/components/ui/field'

const { repository } = defineProps<{ repository: string }>()
const encoded = computed(() => encodeURIComponent(repository))
const path = computed(() => `/api/repositories/${encoded.value}/setup-checks`)
interface Report {
  commit: string | null
  projects: {
    manifest: string
    stack: string[]
    manager: string
    commands: string[]
    warning: string
  }[]
  omitted: number
  ci: string[]
  skills: number
  setup: boolean
  ticket_check: boolean
  main_check: boolean
  containment: string
}
const scan = useQuery({
  queryKey: computed(() => ['setup-report', repository]),
  queryFn: ({ signal }) => ask<Report>(`/api/repositories/${encoded.value}/setup-report`, signal),
  retry: false,
})
const report = scan.data
const blocked = computed(
  () =>
    scan.isFetching.value ||
    (!scan.isError.value && (!report.value?.commit || !report.value.main_check)),
)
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
    <p class="text-sm">{{ repository }} · Repository setup</p>
    <p v-if="scan.isError.value" class="text-sm">
      Could not inspect this repository. You can still try verification.
    </p>
    <template v-else-if="report">
      <template v-if="report.commit">
        <p class="text-muted-foreground text-sm">
          Default branch · <code>{{ report.commit.slice(0, 8) }}</code> · {{ report.skills }} skill
          files · {{ report.ci.join(', ') || 'No recognized CI files' }}
        </p>
        <Empty v-if="!report.projects.length">
          <EmptyHeader>
            <EmptyDescription>No recognized project manifests.</EmptyDescription>
          </EmptyHeader>
        </Empty>
        <div v-for="project in report.projects" :key="project.manifest" class="grid gap-1 text-sm">
          <code class="break-all">{{ project.manifest }}</code>
          <p>{{ [...project.stack, project.manager].filter(Boolean).join(' · ') }}</p>
          <p v-if="project.warning">{{ project.warning }}</p>
          <p v-if="project.commands.length">Suggested checks in this directory</p>
          <code v-for="command in project.commands" :key="command">{{ command }}</code>
        </div>
        <p v-if="report.omitted" class="text-sm">{{ report.omitted }} more manifests omitted.</p>
        <p class="text-sm">
          Local settings · Sandbox {{ report.containment }} · Setup
          {{ report.setup ? 'configured' : 'unset' }} · Ticket check
          {{ report.ticket_check ? 'configured' : 'unset' }}
        </p>
        <p v-if="report.main_check" class="text-sm">
          Verify runs the configured default branch check. Suggestions are never run automatically.
        </p>
        <p v-else class="text-sm">
          Set <code>main</code> under <code>[checks]</code> in
          <code>.code-factory/config.toml</code>, then scan again.
        </p>
      </template>
      <p v-else class="text-sm">Commit or fetch the default branch, then scan again.</p>
    </template>
    <Button
      type="button"
      variant="secondary"
      :disabled="sending || pending || blocked"
      @click="verify()"
    >
      Verify {{ repository }} checks
    </Button>
    <Button
      type="button"
      variant="outline"
      :disabled="scan.isFetching.value"
      @click="scan.refetch()"
      >{{ scan.isFetching.value ? 'Scanning…' : 'Scan again' }}</Button
    >
    <output
      v-if="result"
      aria-label="Repository setup result"
      class="text-muted-foreground text-sm"
    >
      Default branch · <code>{{ result.commit.slice(0, 8) }}</code> ·
      {{ result.verdict ?? result.state }}
    </output>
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
