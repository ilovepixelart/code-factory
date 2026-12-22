<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { ask, post, Refused } from '../lib/actions'
import { Button } from '@/components/ui/button'
import { FieldError } from '@/components/ui/field'

const { repository } = defineProps<{ repository: string }>()
const emit = defineEmits<{ verifying: [] }>()
const encoded = computed(() => encodeURIComponent(repository))
const path = computed(() => `/api/repositories/${encoded.value}/setup-checks`)
interface Report {
  ships: boolean
  language: string | null
  recommendation: { manifest: string; reason: string; config: string } | null
  can_create: boolean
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
  latest_check_id?: number | null
  containment: string
  environment: { found: string[]; missing: string[]; advice: string[] }
}
const scan = useQuery({
  queryKey: computed(() => ['setup-report', repository]),
  queryFn: ({ signal }) => ask<Report>(`/api/repositories/${encoded.value}/setup-report`, signal),
  retry: false,
  gcTime: 0,
})
const report = scan.data
const unknownStart = ref(false)
const blocked = computed(
  () =>
    scan.isFetching.value ||
    unknownStart.value ||
    reading.value ||
    (!scan.isError.value && (!report.value?.commit || !report.value.main_check)),
)
interface Result {
  id: number
  commit: string
  state: 'queued' | 'running' | 'finished' | 'lost'
  verdict: string | null
  diagnostic: string
  finished_at?: string | null
}
const run = ref<Result | null>(null)
const sending = ref(false)
const refusal = ref('')
const client = useQueryClient()
const check = computed(() => run.value?.id ?? report.value?.latest_check_id)
function active(row?: Result | null) {
  return row?.state === 'running' || row?.state === 'queued'
}
// A successful scan supersedes the last submission, including when the settings changed.
watch(scan.isFetching, (loading) => {
  if (loading || !scan.isSuccess.value) return
  // An older report has no check ID. Keep this tab's receipt only on the same commit.
  if (report.value?.latest_check_id !== undefined || report.value?.commit !== run.value?.commit)
    run.value = null
  unknownStart.value = false
  refusal.value = ''
})
const status = useQuery({
  queryKey: computed(() => ['setup-check', repository, check.value]),
  enabled: computed(() => !!check.value),
  queryFn: async ({ signal }) => {
    const id = check.value
    const commit = run.value?.commit ?? report.value?.commit
    const row = await ask<Result>(`${path.value}/${String(id)}`, signal)
    if (row.id !== id || row.commit !== commit) throw new Error('Unexpected verification result')
    return row
  },
  retry: false,
  gcTime: 0,
  // Live events usually arrive first. Poll only active checks if a notification is missed.
  refetchInterval: ({ state }) => (state.status === 'success' && active(state.data) ? 5000 : false),
})
const reading = computed(() => !!check.value && !status.isSuccess.value)
const result = computed(() => (status.isError.value ? null : (status.data.value ?? run.value)))
const pending = computed(() => active(result.value))
const retry = computed(() => result.value && !pending.value && result.value.verdict !== 'passed')
watch(result, (current, previous) => {
  if (current && !active(current) && (active(previous) || current.id === run.value?.id))
    void client.invalidateQueries({ queryKey: ['project-health'] })
})
function refused(error: unknown) {
  unknownStart.value = !(error instanceof Refused && error.status && error.status < 500)
  refusal.value = unknownStart.value
    ? 'The start was not confirmed. Scan again to check whether verification started.'
    : String(error instanceof Error ? error.message : error)
}
async function verify(apply = false): Promise<void> {
  if (sending.value || pending.value || reading.value || unknownStart.value) return
  const preview = report.value
  emit('verifying')
  sending.value = true
  refusal.value = ''
  try {
    if (apply && preview?.recommendation) {
      run.value = await post<Result>(`/api/repositories/${encoded.value}/apply-setup`, {
        commit: preview.commit,
        config: preview.recommendation.config,
      })
    } else {
      run.value = await post<Result>(path.value, {})
    }
  } catch (error) {
    refused(error)
  } finally {
    if (apply && run.value) await scan.refetch()
    sending.value = false
  }
}
</script>

<template>
  <div class="grid min-w-0 grid-cols-1 justify-items-start gap-2 py-2 wrap-anywhere">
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
        <p class="text-sm">Primary language · {{ report.language ?? 'Undetermined' }}</p>
        <div v-if="report.environment" class="grid gap-1 text-sm" aria-label="Environment checks">
          <p v-if="report.environment.found.length" class="text-muted-foreground">
            Found on Factory’s trusted PATH · {{ report.environment.found.join(', ') }}
          </p>
          <FieldError v-if="report.environment.missing.length"
            >Missing tools · {{ report.environment.missing.join(', ') }}. Install them on the
            Factory machine or update its PATH, then scan again.</FieldError
          >
          <p v-for="note in report.environment.advice" :key="note">{{ note }}</p>
        </div>
        <div
          v-if="report.recommendation"
          class="grid w-full min-w-0 gap-3 py-2 text-sm md:grid-cols-2"
        >
          <div class="grid content-start gap-2">
            <p>
              Recommended settings for <code>{{ report.recommendation.manifest }}</code>
            </p>
            <p>{{ report.recommendation.reason }}</p>
            <template v-if="report.can_create">
              <p>
                Saves repository settings in the database and runs setup and checks in a clean
                checkout. Only run scripts from trusted repositories.
              </p>
              <Button
                class="justify-self-start"
                type="button"
                :disabled="
                  sending ||
                  pending ||
                  reading ||
                  unknownStart ||
                  scan.isFetching.value ||
                  Boolean(report.environment?.missing.length)
                "
                @click="verify(true)"
                >Apply and verify {{ repository }}</Button
              >
            </template>
            <p v-else>Review only. Existing settings are preserved.</p>
          </div>
          <pre class="bg-muted min-w-0 overflow-auto p-3 whitespace-pre-wrap">{{
            report.recommendation.config
          }}</pre>
        </div>
        <div
          v-for="project in report.projects"
          :key="project.manifest"
          class="flex flex-wrap items-center gap-2 text-sm"
        >
          <code class="break-all">{{ project.manifest }}</code>
          <p>{{ [...project.stack, project.manager].filter(Boolean).join(' · ') }}</p>
          <p v-if="project.warning">{{ project.warning }}</p>
          <p v-if="project.commands.length" class="text-muted-foreground">Available checks</p>
          <code v-for="command in project.commands" :key="command" class="bg-muted rounded px-1">{{
            command
          }}</code>
        </div>
        <p v-if="report.omitted" class="text-sm">{{ report.omitted }} more manifests omitted.</p>
        <p class="text-sm">
          Local settings · Sandbox {{ report.containment }} · Setup command
          {{ report.setup ? 'configured' : 'unset' }} · Ticket check
          {{ report.ticket_check ? 'configured' : 'unset' }}
        </p>
        <p class="text-sm">
          Delivery ·
          {{ report.ships ? 'Push branch and open a pull request' : 'Local commit and review' }}
        </p>
        <p v-if="report.main_check" class="text-sm">
          Verify runs the configured default branch check. Suggestions are never run automatically.
        </p>
        <p v-else-if="!report.recommendation || !report.can_create" class="text-sm">
          Set <code>main</code> under <code>[checks]</code> in Repository settings, then scan again.
        </p>
      </template>
      <p v-else class="text-sm">Commit or fetch the default branch, then scan again.</p>
    </template>
    <div class="flex flex-wrap gap-2">
      <Button
        v-if="!report?.can_create || !report.recommendation || scan.isError.value"
        type="button"
        variant="secondary"
        :disabled="sending || pending || blocked"
        @click="verify(false)"
      >
        {{ retry ? 'Retry' : 'Verify' }} {{ repository }} checks
      </Button>
      <Button
        type="button"
        variant="outline"
        :disabled="sending || scan.isFetching.value"
        @click="scan.refetch()"
        >{{ scan.isFetching.value ? 'Scanning…' : 'Scan again' }}</Button
      >
    </div>
    <output
      v-if="reading && status.isFetching.value"
      aria-label="Loading verification"
      class="text-sm"
    >
      Reading the last check…
    </output>
    <output
      v-if="result"
      aria-label="Repository setup result"
      class="text-muted-foreground text-sm"
    >
      Default branch · <code>{{ result.commit.slice(0, 8) }}</code> ·
      {{ result.verdict === 'no_verdict' ? 'no verdict' : (result.verdict ?? result.state) }}
      <time v-if="result.finished_at" :datetime="result.finished_at">
        · {{ new Date(result.finished_at).toLocaleString() }}
      </time>
    </output>
    <FieldError v-if="refusal" key="start">{{ refusal }}</FieldError>
    <div v-if="status.isError.value" class="flex flex-wrap items-center gap-2">
      <FieldError
        >Could not read the check status. Reading again won’t start a new check.</FieldError
      >
      <Button
        type="button"
        variant="outline"
        size="sm"
        :disabled="status.isFetching.value"
        @click="status.refetch()"
        >Read status again</Button
      >
    </div>
    <p v-if="result?.state === 'lost'" class="text-sm">
      The check was interrupted. Scan again to confirm the current commit before retrying.
    </p>
    <p v-else-if="retry && !result?.diagnostic" class="text-sm">
      This check has no diagnostic. Inspect the tools and check command before retrying.
    </p>
    <template v-if="result?.diagnostic">
      <p class="text-sm">
        Check the command and working directory in Repository settings, then verify again.
      </p>
      <pre
        aria-label="Check log excerpt"
        class="max-h-60 w-full overflow-auto rounded-md bg-muted p-3 whitespace-pre-wrap text-sm"
        >{{ result.diagnostic }}</pre>
    </template>
  </div>
</template>
