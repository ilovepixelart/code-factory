<script setup lang="ts">
import { computed, ref } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { ask, post } from '../lib/actions'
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
  containment: string
  environment: { found: string[]; missing: string[]; advice: string[] }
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
async function verify(apply = false): Promise<void> {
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
    refusal.value = error instanceof Error ? error.message : String(error)
  } finally {
    if (apply) await scan.refetch()
    sending.value = false
  }
}
</script>

<template>
  <div class="grid min-w-0 justify-items-start gap-2 py-2">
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
                Creates <code>.code-factory/config.toml</code> locally and runs setup and checks in
                a clean checkout. Only run scripts from trusted projects.
              </p>
              <Button
                class="justify-self-start"
                type="button"
                :disabled="
                  sending ||
                  pending ||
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
          Local settings · Sandbox {{ report.containment }} · Setup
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
          Set <code>main</code> under <code>[checks]</code> in
          <code>.code-factory/config.toml</code>, then scan again.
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
        Verify {{ repository }} checks
      </Button>
      <Button
        type="button"
        variant="outline"
        :disabled="scan.isFetching.value"
        @click="scan.refetch()"
        >{{ scan.isFetching.value ? 'Scanning…' : 'Scan again' }}</Button
      >
    </div>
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
