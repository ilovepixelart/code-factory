<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { ask } from '@/lib/actions'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Alert, AlertDescription } from '@/components/ui/alert'

interface Checkout {
  name: string
  commit: string
  revision: string
  lockfile: string
  slots: number
  budget: number | null
  sandbox: boolean
  dependencies: string
  environment_failed: boolean
  tools: string[]
  blockers: string[]
}

interface Machine {
  name: string
  version: string
  schema_revision: string
  online: boolean
  last_seen: string
  slots: number | null
  agents: string[]
  unavailable_agents: string[]
  missing_credentials?: string[]
  runtimes: string[]
  repositories: Checkout[]
  running: string[]
  waiting: string[]
  cost: number
  connection_limit: number
}

interface Swarm {
  local: string
  machines: Machine[]
  clients: number
  connection_limit: number
  reserved: number
  unknown: number
  headroom: number
}

const { data, error, refetch, isFetching } = useQuery({
  queryKey: ['swarm'],
  queryFn: ({ signal }) => ask<Swarm>('/api/swarm', signal),
  refetchInterval: 15000,
})
const online = computed(() => (data.value?.machines ?? []).filter((m) => m.online))
const poolLimit = computed(() => online.value.reduce((total, m) => total + m.connection_limit, 0))
const short = (value: string) => value.slice(0, 10) || 'Unknown'
</script>

<template>
  <div class="page-wide flex flex-col gap-6 wrap-anywhere">
    <header class="flex flex-wrap items-center justify-between gap-4">
      <div>
        <p class="text-sm text-muted-foreground">
          <template v-if="data?.local === ''">
            This Factory runs in standalone mode and does not publish a machine report.
            <RouterLink to="/repositories" class="underline underline-offset-4"
              >View local repository readiness</RouterLink
            >
          </template>
          <template v-else
            >Named machines report every 30 seconds. Reports expire after two minutes.</template
          >
        </p>
      </div>
      <Button type="button" variant="outline" :disabled="isFetching" @click="refetch()"
        >Refresh</Button
      >
    </header>
    <Alert v-if="error" variant="destructive"
      ><AlertDescription>{{
        data
          ? 'Couldn’t refresh machine status. Previous results may be stale.'
          : 'Couldn’t load machine status. Use Refresh to try again.'
      }}</AlertDescription></Alert
    >
    <template v-if="data">
      <dl class="grid grid-cols-2 gap-4 border-y py-4 md:grid-cols-4">
        <div>
          <dt class="text-muted-foreground text-sm">Machines online</dt>
          <dd class="font-semibold text-lg tabular-nums">
            <template v-if="data.machines.length"
              >{{ online.length }} / {{ data.machines.length }}</template
            >
            <template v-else>No reports</template>
          </dd>
        </div>
        <div>
          <dt class="text-muted-foreground text-sm">Database clients</dt>
          <dd class="font-semibold text-lg tabular-nums">
            {{ data.clients }} / {{ data.connection_limit }}
          </dd>
        </div>
        <div>
          <dt class="text-muted-foreground text-sm">Free connections</dt>
          <dd class="font-semibold text-lg tabular-nums">
            {{ data.unknown ? 'Up to ' : '' }}{{ data.headroom }}
          </dd>
        </div>
        <div>
          <dt class="text-muted-foreground text-sm">Online pool limits</dt>
          <dd class="font-semibold text-lg tabular-nums">{{ poolLimit }}</dd>
        </div>
      </dl>
      <Alert v-if="poolLimit >= data.connection_limit - data.reserved" variant="destructive"
        ><AlertDescription
          >Combined pools could exhaust PostgreSQL. Reduce pool limits before adding another
          machine.</AlertDescription
        ></Alert
      >
      <p v-if="!data.machines.length">
        {{
          data.local
            ? 'No report yet. Check that the named Factory is running and connected.'
            : 'No named machines have reported.'
        }}
      </p>
      <section
        v-for="m in data.machines"
        :key="m.name"
        class="flex flex-col gap-3 rounded-lg border bg-card p-4"
      >
        <header class="flex flex-wrap items-center gap-2">
          <h2 class="text-sm font-semibold">{{ m.name || 'Local Factory' }}</h2>
          <Badge :variant="m.online ? 'secondary' : 'destructive'">{{
            m.online ? 'Online' : 'Offline'
          }}</Badge>
          <Badge v-if="data.local === m.name" variant="outline">This board</Badge>
          <span class="ml-auto text-sm text-muted-foreground"
            >Last seen {{ new Date(m.last_seen).toLocaleString() }}</span
          >
        </header>
        <p class="text-sm">
          Factory {{ m.version }} · Schema {{ m.schema_revision }} · {{ m.running.length }} running
          ·
          {{
            !m.online || (!m.agents.length && !m.runtimes.length)
              ? 'Unavailable for dispatch'
              : m.slots === null
                ? 'No overall slot limit'
                : Math.max(0, m.slots - m.running.length) + ' slots free'
          }}
          · {{ m.cost.toFixed(2) }} USD in active runs
        </p>
        <p class="text-sm text-muted-foreground">
          {{
            m.agents.join(' · ') || (m.runtimes.length ? 'Default agent' : 'No available agents')
          }}
          · Available runtimes
          {{ m.runtimes.join(', ') || 'none' }}
        </p>
        <Alert v-if="m.unavailable_agents.length" key="unavailable" variant="destructive"
          ><AlertDescription>
            Unavailable agents {{ m.unavailable_agents.join(', ') }}
          </AlertDescription></Alert
        >
        <Alert v-if="m.missing_credentials?.length" key="credentials" variant="destructive"
          ><AlertDescription>
            Check local credentials for {{ m.missing_credentials.join(', ') }}
          </AlertDescription></Alert
        >
        <Alert v-if="!m.online && m.running.length" key="offline" variant="destructive"
          ><AlertDescription>
            Reconnect the owning machine before handing off unfinished work.
          </AlertDescription></Alert
        >
        <div
          v-for="repo in m.repositories"
          :key="repo.name"
          class="flex flex-col gap-1 border-t pt-3 text-sm"
        >
          <div class="flex flex-wrap items-center gap-2">
            <strong>{{ repo.name }}</strong>
            <Badge
              :variant="repo.blockers.length || repo.environment_failed ? 'destructive' : 'outline'"
              >{{
                !m.online
                  ? 'Stale'
                  : repo.blockers.length || repo.environment_failed
                    ? 'Needs attention'
                    : 'Preflight passed'
              }}</Badge
            >
            <span>{{ repo.slots }} slots · Sandbox {{ repo.sandbox ? 'on' : 'off' }}</span>
            <span v-if="repo.budget !== null">· Monthly budget {{ repo.budget }} USD</span>
          </div>
          <p class="text-muted-foreground break-words">
            Commit {{ short(repo.commit) }} · Config {{ short(repo.revision) }} · Lock
            {{ short(repo.lockfile) }} · {{ repo.tools.join(', ') }} ·
            {{
              repo.dependencies === 'Setup completed' ? 'Main check recorded' : repo.dependencies
            }}
          </p>
          <Alert v-for="reason in repo.blockers" :key="reason" variant="destructive"
            ><AlertDescription>{{ reason }}</AlertDescription></Alert
          >
        </div>
        <Collapsible
          v-if="m.running.length || m.waiting.length"
          default-open
          class="border-t pt-3 text-sm"
        >
          <CollapsibleTrigger as-child
            ><Button type="button" variant="ghost">
              {{ m.running.length }} active · {{ m.waiting.length }} waiting
            </Button></CollapsibleTrigger
          ><CollapsibleContent>
            <p v-for="run in m.running" :key="run" class="mt-2">{{ run }}</p>
            <p v-for="reason in m.waiting" :key="reason" class="mt-2 text-muted-foreground">
              {{ reason }}
            </p>
          </CollapsibleContent></Collapsible
        >
      </section>
    </template>
    <output v-else-if="!error" aria-label="Swarm status">Reading machine reports…</output>
  </div>
</template>
