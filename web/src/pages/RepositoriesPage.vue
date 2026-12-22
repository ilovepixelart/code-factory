<script setup lang="ts">
import { Alert, AlertDescription } from '@/components/ui/alert'
import ManagedRepository from '@/components/ManagedRepository.vue'
import RepositorySettings from '@/components/RepositorySettings.vue'
import { FieldError } from '@/components/ui/field'
import { Empty, EmptyDescription, EmptyTitle } from '@/components/ui/empty'
import { computed, ref, inject, useTemplateRef } from 'vue'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Settings02Icon, PlusSignIcon } from '@hugeicons/core-free-icons'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { readAgain } from '@/lib/queries'
import { ask } from '@/lib/actions'
import ActiveWorkPackages from '@/components/ActiveWorkPackages.vue'
import { NEW_TICKET } from '@/lib/openTicket'
import { useRepositorySources } from '@/lib/repositorySources'
import { hosts, linkedCount } from '@/lib/gitProviders'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import RepositorySetupCheck from '@/components/RepositorySetupCheck.vue'
import ContentCard from '@/components/ContentCard.vue'
import { ItemGroup } from '@/components/ui/item'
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
const openTicket = inject(NEW_TICKET, () => undefined)
const client = useQueryClient()
const queryKey = ['project-health']
const scan = useQuery({
  queryKey,
  queryFn: ({ signal }) => ask<Host>('/api/project-health', signal),
  refetchInterval: 30000,
})
const host = scan.data
const { filter, account, source, unavailable, loading, refreshSources, showAll } =
  useRepositorySources()
const repositories = computed(() => {
  const rows = host.value?.repositories ?? []
  return filter.value ? rows.filter((repo) => source(repo.name) === filter.value) : rows
})
function refresh() {
  void scan.refetch()
  refreshSources()
}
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
const added = ref('')
const visible = computed(() => {
  const rows = onlyIssues.value ? attention.value : repositories.value
  const first = rows.find((row) => row.name === added.value)
  return first ? [first, ...rows.filter((row) => row !== first)] : rows
})
// A new scan can remove a filtered row while its draft is open. Keep one editor on the page.
const editor = useTemplateRef<InstanceType<typeof RepositorySettings>>('editor')
const expanded = ref('')
function saved(name: string, created = false) {
  if (created) {
    void showAll()
    onlyIssues.value = false
    added.value = name
    expanded.value = ''
  }
  void readAgain(client, queryKey, scan)
  void client.invalidateQueries({ queryKey: ['setup-report', name] })
}
</script>
<template>
  <Teleport to="#header-controls"><ManagedRepository @created="saved($event, true)" /></Teleport>
  <RepositorySettings ref="editor" @saved="saved($event)" />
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
        @click="refresh()"
        >{{ scan.isFetching.value ? 'Checking readiness…' : 'Refresh report' }}</Button
      >
    </header>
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
    <div
      v-if="filter"
      class="flex flex-wrap items-baseline justify-between gap-2 rounded-lg border bg-card p-4 text-sm"
    >
      <div v-if="account" class="min-w-0 wrap-anywhere">
        <h2 class="font-semibold">{{ hosts[account.host] }} · {{ account.namespace }}</h2>
        <p class="text-muted-foreground">
          {{ linkedCount(account.repository_count) }}
          <template v-if="host && !loading && !unavailable">
            · {{ repositories.length }} tracked on this Factory
            <span v-if="account.repository_count > repositories.length" class="block">
              Saved links can remain after a checkout stops being tracked.
            </span>
          </template>
        </p>
      </div>
      <span v-else-if="!loading && !unavailable">This provider is no longer configured.</span>
      <RouterLink to="/repositories" class="underline underline-offset-4"
        >View all repositories</RouterLink
      >
    </div>
    <Alert v-if="unavailable" key="sources" variant="destructive">
      <AlertDescription
        >Could not refresh repository sources. Use Refresh report to try again.</AlertDescription
      >
    </Alert>
    <output v-if="filter && loading && host" aria-label="Provider filter"
      >Loading linked repositories…</output
    >
    <SectionCard
      v-if="host && (!filter || (account && !loading && !unavailable))"
      heading="repository-readiness"
      title="Repository readiness"
      :count="repositories.length"
      :empty="!visible.length"
    >
      <template #action>
        <Button
          type="button"
          size="sm"
          variant="outline"
          :aria-pressed="onlyIssues"
          @click="onlyIssues = !onlyIssues"
          >{{ onlyIssues ? 'Show all' : 'Needs attention' }} ({{
            onlyIssues ? repositories.length : attention.length
          }})</Button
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
          <EmptyTitle v-if="filter && !repositories.length" key="provider"
            >No tracked repositories for this provider</EmptyTitle
          >
          <EmptyTitle v-else key="all">{{
            repositories.length ? 'No reported failures.' : 'No repositories'
          }}</EmptyTitle>
          <EmptyDescription v-if="!filter && !repositories.length"
            >Choose a provider and repository with Add repository.</EmptyDescription
          >
        </Empty>
      </template>
      <ItemGroup v-if="visible.length" aria-label="Repositories" class="gap-3">
        <ContentCard
          v-for="repo in visible"
          :key="repo.name"
          role="listitem"
          class="@container p-4"
          :class="{ 'ring-2 ring-primary/50': repo.name === added }"
        >
          <div
            class="grid items-center gap-3 @xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1fr)] @4xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)_minmax(0,1fr)_auto]"
          >
            <div class="min-w-0">
              <div class="flex flex-wrap items-center gap-2">
                <h3 class="wrap-anywhere font-semibold">{{ repo.name }}</h3>
                <Badge v-if="repo.name === added" variant="secondary">Just added</Badge>
              </div>
              <div class="mt-1 flex flex-wrap items-center gap-2">
                <Badge v-if="source(repo.name) !== undefined && !unavailable" variant="secondary">
                  {{ source(repo.name) === null ? 'Local checkout' : 'Managed clone' }}
                </Badge>
                <Badge variant="outline">{{
                  repo.publishes === null || repo.publishes === undefined
                    ? 'Unknown delivery'
                    : repo.publishes
                      ? 'Remote PR'
                      : 'Local review'
                }}</Badge>
                <code class="text-sm text-muted-foreground">{{
                  repo.commit.slice(0, 9) || 'No default branch'
                }}</code>
              </div>
            </div>
            <div class="min-w-0 wrap-anywhere">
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
            <div
              class="flex flex-wrap items-center gap-2 @xl:col-span-full @4xl:col-span-1 @4xl:justify-end"
            >
              <Button
                type="button"
                size="sm"
                variant="outline"
                :aria-label="'Inspect ' + repo.name"
                :aria-expanded="expanded === repo.name"
                @click="expanded = expanded === repo.name ? '' : repo.name"
                >{{ expanded === repo.name ? 'Close' : 'Inspect' }}</Button
              >
              <Button
                type="button"
                variant="secondary"
                size="sm"
                aria-haspopup="dialog"
                :aria-label="'Repository settings for ' + repo.name"
                :disabled="editor?.saving"
                @click="editor?.show($event, repo.name)"
              >
                <HugeiconsIcon
                  :icon="Settings02Icon"
                  data-icon="inline-start"
                  aria-hidden="true"
                />Settings
              </Button>
              <Button
                type="button"
                size="sm"
                :variant="repo.name === added ? 'default' : 'outline'"
                aria-haspopup="dialog"
                :aria-label="'New ticket for ' + repo.name"
                @click="openTicket(repo.name)"
              >
                <HugeiconsIcon :icon="PlusSignIcon" data-icon="inline-start" aria-hidden="true" />
                New ticket
              </Button>
            </div>
          </div>
          <FieldError v-for="reason in repo.blockers" :key="reason" class="mt-2">
            {{ reason }}
          </FieldError>
          <FieldError v-if="repo.environment_failed" class="mt-2">
            Inspect setup, repair the environment and rerun verification to resume automatic work.
          </FieldError>
          <RepositorySetupCheck
            v-if="expanded === repo.name"
            :repository="repo.name"
            class="mt-3 border-t"
          />
        </ContentCard>
      </ItemGroup>
    </SectionCard>
    <ActiveWorkPackages v-if="!filter" />
  </div>
</template>
