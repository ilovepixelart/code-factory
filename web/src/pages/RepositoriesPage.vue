<script setup lang="ts">
import { Alert, AlertDescription } from '@/components/ui/alert'
import ManagedRepository from '@/components/ManagedRepository.vue'
import RepositorySettings from '@/components/RepositorySettings.vue'
import { FieldError } from '@/components/ui/field'
import { Empty, EmptyDescription, EmptyTitle } from '@/components/ui/empty'
import { computed, ref, inject } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { ask } from '@/lib/actions'
import { BOARD } from '@/lib/live'
import { STAGES, STAGE_LABELS } from '@/lib/board'
import { ticketHref } from '@/lib/ticket'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import RepositorySetupCheck from '@/components/RepositorySetupCheck.vue'
import SectionCard from '@/components/SectionCard.vue'
import SchedulerPass from '@/components/ticket/SchedulerPass.vue'

interface Checkout {
  name: string
  commit: string
  publishes?: boolean | null
  gates?: string[]
  dependencies: string
  main_status?: string
  environment_failed: boolean
  blockers: string[]
}
interface Host {
  missing_credentials: string[]
  unavailable_agents: string[]
  repositories: Checkout[]
}
const board = inject(BOARD, null)
const scan = useQuery({
  queryKey: ['project-health'],
  queryFn: ({ signal }) => ask<Host>('/api/project-health', signal),
  refetchInterval: 30000,
})
const host = scan.data
const repositories = computed(() => host.value?.repositories ?? [])
function needsHelp(repo: Checkout) {
  return (
    repo.environment_failed ||
    repo.blockers.length > 0 ||
    repo.main_status === 'Failed' ||
    !repo.commit
  )
}
const attention = computed(() => repositories.value.filter(needsHelp))
const onlyIssues = ref(false)
const expanded = ref('')
const groups = computed(() => {
  const cards = STAGES.flatMap((stage) => board?.board.value?.columns[stage] ?? [])
  const entries = new Map<string, typeof cards>()
  for (const card of cards) {
    const label = card.labels.find((item) => /^group-[a-f0-9]{12}$/.test(item))
    if (!label) continue
    const rows = entries.get(label) ?? []
    rows.push(card)
    entries.set(label, rows)
  }
  return [...entries].filter(([, items]) => items.some((item) => item.stage !== 'merged'))
})
</script>
<template>
  <div class="page-wide grid min-w-0 grid-cols-1 gap-6">
    <header class="flex flex-wrap items-start justify-between gap-3">
      <div>
        <p class="text-sm text-muted-foreground">
          Readiness on this Factory ·
          <RouterLink to="/swarm" class="underline underline-offset-4"
            >View all machines</RouterLink
          >
        </p>
        <SchedulerPass />
      </div>
      <Button
        type="button"
        variant="outline"
        :disabled="scan.isFetching.value"
        @click="scan.refetch()"
        >{{ scan.isFetching.value ? 'Checking readiness…' : 'Refresh report' }}</Button
      >
    </header>
    <ManagedRepository @created="onlyIssues = false" />
    <Alert v-if="scan.isError.value" variant="destructive">
      <AlertDescription>{{
        host
          ? 'Could not refresh readiness. Showing the last successful scan.'
          : 'Could not load repository readiness. Use Refresh report to try again.'
      }}</AlertDescription>
    </Alert>
    <output v-else-if="!host" aria-label="Repository readiness" class="text-sm"
      >Checking local repositories and tools…</output
    >
    <SectionCard
      v-if="host"
      heading="repository-readiness"
      title="Repository readiness"
      :count="repositories.length + ' repositories · ' + attention.length + ' need attention'"
      :empty="!repositories.length || (onlyIssues && !attention.length)"
    >
      <template #action>
        <Button
          type="button"
          size="sm"
          variant="outline"
          :aria-pressed="onlyIssues"
          @click="onlyIssues = !onlyIssues"
          >{{ onlyIssues ? 'Show all' : 'Needs attention only' }}</Button
        >
      </template>
      <template #toolbar>
        <p class="text-sm text-muted-foreground">
          Last scan {{ new Date(scan.dataUpdatedAt.value).toLocaleString() }} · Scans run every 30
          seconds.
        </p>
        <p v-if="host.missing_credentials?.length" role="alert">
          Reconnect agents in <a class="underline" href="/agents">Agents</a> ·
          {{ host.missing_credentials.join(', ') }}
        </p>
        <p v-if="host.unavailable_agents.length" class="text-sm">
          Unavailable agents · {{ host.unavailable_agents.join(', ') }}
        </p>
      </template>
      <template #empty>
        <Empty>
          <EmptyTitle>{{
            repositories.length ? 'No reported failures.' : 'No repositories'
          }}</EmptyTitle>
          <EmptyDescription v-if="!repositories.length"
            >Choose a provider and repository above to get started.</EmptyDescription
          >
        </Empty>
      </template>
      <div class="grid grid-cols-1 gap-3">
        <article
          v-for="repo in onlyIssues ? attention : repositories"
          :key="repo.name"
          class="rounded-lg border p-4 text-sm"
        >
          <div class="grid items-center gap-3 md:grid-cols-[1.2fr_1fr_1fr_1fr_auto]">
            <div class="min-w-0">
              <h3 class="break-all font-semibold">{{ repo.name }}</h3>
              <code class="text-sm text-muted-foreground">{{
                repo.commit.slice(0, 9) || 'No default branch'
              }}</code>
            </div>
            <div>
              <p class="text-sm text-muted-foreground">Configured checks</p>
              {{ repo.gates?.join(' · ') || 'None reported' }}
            </div>
            <div>
              <p class="text-sm text-muted-foreground">
                Main · {{ repo.main_status ?? 'Unverified' }}
              </p>
              {{
                repo.dependencies === 'Setup completed'
                  ? 'Check recorded for this commit'
                  : repo.dependencies
              }}
            </div>
            <Badge variant="outline">{{
              repo.publishes === null || repo.publishes === undefined
                ? 'Unknown delivery'
                : repo.publishes
                  ? 'Remote PR'
                  : 'Local review'
            }}</Badge>
            <Button
              type="button"
              size="sm"
              variant="outline"
              :aria-label="'Inspect ' + repo.name"
              :aria-expanded="expanded === repo.name"
              @click="expanded = expanded === repo.name ? '' : repo.name"
              >{{ expanded === repo.name ? 'Close' : 'Inspect' }}</Button
            >
          </div>
          <FieldError v-for="reason in repo.blockers" :key="reason" class="mt-2">
            {{ reason }}
          </FieldError>
          <FieldError v-if="repo.environment_failed" class="mt-2">
            Inspect setup, repair the environment and rerun verification to resume automatic work.
          </FieldError>
          <RepositorySettings :name="repo.name" />
          <RepositorySetupCheck
            v-if="expanded === repo.name"
            :repository="repo.name"
            class="mt-3 border-t"
          />
        </article></div
    ></SectionCard>
    <section v-if="groups.length" class="grid gap-3" aria-label="Active work packages">
      <h2 class="font-semibold">Active work packages</h2>
      <article
        v-for="[label, items] in groups"
        :key="label"
        class="grid gap-2 rounded-lg border p-4 text-sm"
      >
        <h3 class="font-medium">
          {{ items[0]?.title }} · {{ items.filter((item) => item.stage === 'merged').length }} of
          {{ items.length }} merged
        </h3>
        <a
          v-for="item in items"
          :key="ticketHref(item.repository, item.id)"
          :href="ticketHref(item.repository, item.id)"
          class="flex flex-wrap justify-between gap-2 border-t py-2 hover:underline"
        >
          <span>{{ item.repository }} · {{ item.id }}</span>
          <span
            >{{ STAGE_LABELS[item.stage] }} ·
            {{
              item.runs.length
                ? 'Running'
                : item.blocked || item.halted || item.queue || item.hold?.detail || 'No active run'
            }}</span
          >
        </a>
      </article>
    </section>
  </div>
</template>
