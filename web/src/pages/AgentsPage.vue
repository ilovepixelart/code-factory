<script setup lang="ts">
import { modelsByHarness } from '../lib/harnessModels'
import { BotIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { computed, nextTick, useTemplateRef, shallowRef, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AgentCard from '../components/AgentCard.vue'
import ClaudeAgentsSection from '../components/ClaudeAgentsSection.vue'
import ConnectionsSection from '../components/ConnectionsSection.vue'
import SectionCard from '../components/SectionCard.vue'
import { ItemGroup } from '@/components/ui/item'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import PageNav from '../components/PageNav.vue'
import StaleReadNotice from '../components/StaleReadNotice.vue'
import ReadState from '../components/ReadState.vue'
import RunOrderSection from '../components/RunOrderSection.vue'
import ScorersSection from '../components/ScorersSection.vue'
import type { ClaudeAgent } from '../generated/ClaudeAgent'
import type { Unread } from '../generated/Unread'
import type { Scorer } from '../lib/scorers'
import {
  modelsByConnection,
  reachOf,
  runsHere,
  type ConnectionList,
  type ConnectionStatus,
} from '../lib/connections'
import { ask } from '../lib/actions'
import { latest } from '../lib/latest'
import { linkTo, LIST_SIZE, usePaged } from '../lib/paging'
import { refusalText, undone } from '../lib/notice'
import { readAgain, useApplied, usePageRead } from '../lib/queries'
import { keys } from '../lib/queryKeys'
import { useQueryClient } from '@tanstack/vue-query'
import { FieldError } from '@/components/ui/field'
import { rosterCards, changesOf, type AgentList } from '../lib/roster'
import LocalHarnesses from '../components/LocalHarnesses.vue'
import PluginSkills from '../components/PluginSkills.vue'
import McpSection from '../components/McpSection.vue'
import AgentsTabs from '../components/AgentsTabs.vue'

// The agents and the connections defined on this machine, added, changed and removed in place;
// live updates announce what each agent is doing in the status
// region; the connections are checked when the page opens and on Check, the cards keeping the
// order of the last finished check while one runs, so a pressed Check does not move away. Only
// the latest check applies its answer; a refused one says why and leaves the last answer shown.
// A first read of the agents the board refuses says why in place of the page.

const route = useRoute()
const onSkills = computed(() => route.query.tab === 'skills')
const onMcp = computed(() => route.query.tab === 'mcp')
const onConnections = computed(() => route.query.tab === 'connections')

const list = shallowRef<AgentList | null>(null)
const connections = shallowRef<ConnectionList | null>(null)
const read = computed(() => (onConnections.value ? connections.value : list.value))
const status = shallowRef<(ConnectionStatus & { receivedAt: string }) | null>(null)
const checking = ref(false)
const checkRefusal = ref('')
const checkFailed = computed(() => `The connection check failed: ${checkRefusal.value}`)
const checks = latest()
const claude = shallowRef<{ agents: ClaudeAgent[]; unread: Unread[] } | null>(null)
const scorers = shallowRef<Scorer[]>([])
const said = ref('')
const now = ref(Date.now() / 1000)
const models = computed(() => (status.value ? modelsByConnection(status.value) : {}))
const harnessModels = computed(() => modelsByHarness(list.value, connections.value, models.value))
// Keep the card order while someone is interacting with it. A dialog lives outside
// the grid, so the pointer and focus can both leave while its draft is still open.
const held = ref<string[] | null>(null)
type Holder = 'pointer' | 'focus' | 'editor'
const holders = new Set<Holder>()
function hold(by: Holder): void {
  held.value ??= cards.value.map((agent) => agent.name)
  holders.add(by)
}
function release(by: Holder): void {
  holders.delete(by)
  if (!holders.size) held.value = null
}
function focusLeft(event: FocusEvent): void {
  if (!(event.currentTarget as Element).contains(event.relatedTarget as Node)) release('focus')
}
const cards = computed(() => rosterCards(list.value, connections.value, status.value, held.value))

const paged = usePaged(() => (list.value ? cards.value : null), 'agents_')
const router = useRouter()
const agentCards = useTemplateRef<InstanceType<typeof AgentCard>[]>('agentCards')

async function editConfigured(name: string): Promise<void> {
  const index = cards.value.findIndex((agent) => agent.name === name)
  if (index < 0) return
  const size = paged.size.value
  const page = Math.floor(index / size) + 1
  if (page !== paged.page.value) {
    await router.push({ query: linkTo(route.query, 'agents_', page, size, LIST_SIZE) })
  }
  await nextTick()
  agentCards.value?.find((card) => card.$props.agent.name === name)?.open()
}

const agents = usePageRead(keys.agents, (signal) =>
  ask<AgentList>('/api/agent-definitions', signal),
)
const listRefusal = computed(() =>
  agents.query.error.value ? refusalText(agents.query.error.value) : '',
)
watch(
  agents.data,
  (read) => {
    if (!read) return
    const changes = list.value ? changesOf(list.value, read) : ''
    if (changes) said.value = changes
    list.value = read
    now.value = Date.now() / 1000
  },
  { immediate: true },
)

// A read the board does not answer leaves what the page showed, until the next change reads again;
// before a first answer the tab says why and offers to read again.
const connectionsRead = useApplied<ConnectionList>(keys.connections, '/api/connections', (read) => {
  connections.value = read
})
const connectionsRefusal = computed(() =>
  connectionsRead.error.value ? refusalText(connectionsRead.error.value) : '',
)

// A save closes its dialog as soon as the board accepts it. Only the list read,
// not a slower check of the models or harnesses, supplies fresh editor values.
function editBlock(refreshing: boolean, refusal: string): string {
  if (refreshing) return 'Refreshing settings…'
  return refusal ? 'Select Read again to refresh settings before editing.' : ''
}
const agentBlock = computed(() => editBlock(agents.query.isFetching.value, listRefusal.value))
const connectionBlock = computed(() =>
  editBlock(connectionsRead.isFetching.value, connectionsRefusal.value),
)

// The first check runs once the connections are first read, answered or not.
watch(
  connectionsRead.isPending,
  (pending) => {
    if (!pending) void check()
  },
  { immediate: true },
)

const claudeRead = useApplied<NonNullable<typeof claude.value>>(
  keys.claudeAgents,
  '/api/claude-agents',
  (read) => (claude.value = read),
)
const scorersRead = useApplied<{ scorers?: Scorer[] }>(keys.scorers, '/api/scorers', (read) => {
  if (Array.isArray(read.scorers)) scorers.value = read.scorers
})

const client = useQueryClient()
async function readConnections(): Promise<void> {
  await readAgain(client, keys.connections, connectionsRead)
}

async function refresh(): Promise<void> {
  await Promise.all([
    agents.refresh(),
    readConnections(),
    readAgain(client, keys.claudeAgents, claudeRead),
    readAgain(client, keys.scorers, scorersRead),
  ])
}

async function check(): Promise<void> {
  const current = checks.take()
  checking.value = true
  checkRefusal.value = ''
  try {
    const read = await ask<ConnectionStatus>('/api/connection-status')
    if (current()) status.value = { ...read, receivedAt: new Date().toLocaleString() }
  } catch (error_) {
    if (current()) checkRefusal.value = refusalText(error_)
  } finally {
    if (current()) checking.value = false
  }
}

async function changed(): Promise<void> {
  await refresh()
  await check()
}
watch(undone, () => void changed())
</script>

<template>
  <Teleport to="#header-controls">
    <AgentsTabs :skills="onSkills" :mcp="onMcp" :connections="onConnections" />
  </Teleport>
  <output aria-label="Agent activity" aria-live="polite" class="sr-only">{{ said }}</output>
  <PluginSkills v-if="onSkills" />
  <McpSection v-else-if="onMcp" />
  <div v-else-if="read" class="page-wide grid grid-cols-1 gap-6">
    <StaleReadNotice
      :reason="onConnections ? connectionsRefusal : listRefusal"
      @retry="void (onConnections ? readConnections() : agents.refresh())"
    />
    <FieldError v-if="list?.problem" key="problem">{{ list.problem }}</FieldError>
    <FieldError v-if="checkRefusal" key="check">{{ checkFailed }}</FieldError>
    <SectionCard
      v-if="!onConnections && list"
      heading="agents-heading"
      title="Agents"
      :count="list.agents.length"
      :description="
        list.starting
          ? ''
          : 'Agents start only by hand: set [agents] slots in repository settings to enable automatic starts.'
      "
      :empty="!list.agents.length"
    >
      <template #empty>
        <Empty>
          <EmptyHeader>
            <EmptyMedia variant="icon"
              ><HugeiconsIcon :icon="BotIcon" aria-hidden="true"
            /></EmptyMedia>
            <EmptyTitle>No agents defined</EmptyTitle>
            <EmptyDescription
              >Every run uses the default agent, each repository's harness and
              model.</EmptyDescription
            >
          </EmptyHeader>
        </Empty>
      </template>
      <template v-if="list.agents.length">
        <ItemGroup
          aria-label="Agents"
          class="grid gap-4 md:grid-cols-2"
          @pointerenter="hold('pointer')"
          @pointerleave="release('pointer')"
          @focusin="hold('focus')"
          @focusout="focusLeft($event)"
        >
          <AgentCard
            v-for="agent in paged.rows.value"
            :key="agent.name"
            ref="agentCards"
            :agent="agent"
            :edit-block="agentBlock"
            :doing="list.doing[agent.name]"
            :last="list.last[agent.name]"
            :model-check="list.checks[agent.name]"
            :local="runsHere(agent, connections)"
            :now="now"
            :runtimes="list.runtimes"
            :gaps="list.gaps"
            :roles="list.roles"
            :connections="connections?.connections.map((c) => c.name) ?? []"
            :models="models"
            :harness-models="harnessModels"
            :reach="reachOf(agent, connections, status, checking)"
            :checking="checking"
            @editing="$event ? hold('editor') : release('editor')"
            @changed="refresh()"
            @check="check()"
          />
        </ItemGroup>
        <PageNav
          label="agents"
          prefix="agents_"
          :total="paged.total.value"
          :page="paged.page.value"
          :size="paged.size.value"
        />
        <p class="text-muted-foreground mt-2 text-sm">
          A column with no agent runs each repository's default harness and model.
        </p>
      </template>
    </SectionCard>
    <LocalHarnesses
      v-if="!onConnections && list"
      :list="list"
      :connections="connections?.connections ?? []"
      :models="models"
      :harness-models="harnessModels"
      :edit-block="agentBlock"
      @edit="editConfigured($event)"
      @changed="refresh()"
    />
    <ScorersSection v-if="!onConnections && scorers.length" :scorers="scorers" />
    <RunOrderSection
      v-if="!onConnections && list?.agents.length"
      :list="list"
      @changed="refresh()"
    />
    <ClaudeAgentsSection
      v-if="!onConnections && claude"
      :agents="claude.agents"
      :unread="claude.unread"
    />
    <ConnectionsSection
      v-if="onConnections && connections"
      :list="connections"
      :edit-block="connectionBlock"
      :status="status"
      :checking="checking"
      @changed="changed()"
      @check="check()"
    />
  </div>
  <ReadState
    v-else
    :key="onConnections ? 'connections' : 'agents'"
    :shape="onConnections ? 'table' : 'cards'"
    :what="onConnections ? 'the connections' : 'the agents'"
    :failed="onConnections ? connectionsRefusal : listRefusal"
    @retry="void (onConnections ? readConnections() : agents.refresh())"
  />
</template>
