<script setup lang="ts">
import EditDialogButton from './EditDialogButton.vue'
import { computed, ref } from 'vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import AgentForm from './AgentForm.vue'
import SectionCard from './SectionCard.vue'
import { PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { failed, useAction } from '@/lib/notice'
import { bodyOf, draftOf, type AgentDraft, type AgentList } from '../lib/roster'
import { useApplied } from '../lib/queries'
import { keys } from '../lib/queryKeys'

const props = defineProps<{
  editBlock?: string | undefined
  list: AgentList
  connections: { name: string; kind: string }[]
  models: Record<string, string[]>
  harnessModels?: Record<string, string[]> | undefined
}>()
const emit = defineEmits<{ changed: []; edit: [name: string] }>()
const { busy, error, send } = useAction()
const adding = ref<AgentDraft | null>(null)
const installed = ref<Record<string, boolean> | null>(null)
const harnessLabels: Record<string, string> = { claude: 'Claude Code', codex: 'Codex' }

useApplied<Record<string, boolean>>(keys.harnesses, '/api/harnesses', (read) => {
  installed.value = read
})
async function add(draft: AgentDraft) {
  if (busy.value) return
  await send('POST', '/api/agent-definitions', bodyOf(draft), () => {
    emit('changed')
  })
  if (!error.value) adding.value = null
  else if (!adding.value) failed(error.value)
}

const configured = computed(() =>
  Object.fromEntries(
    props.list.runtimes.map(
      (runtime) =>
        [runtime, props.list.agents.filter((agent) => agent.runtime === runtime)] as const,
    ),
  ),
)

function setup(requested = ''): void {
  const runtimes = props.list.runtimes
  const runtime =
    requested === '' ? (runtimes.find((name) => installed.value?.[name]) ?? runtimes[0]) : requested
  const start = draftOf(null, runtime)
  if (requested === 'codex') {
    start.connection = props.connections.find((entry) => entry.kind === 'codex-login')?.name ?? ''
  }
  error.value = ''
  adding.value = start
}
</script>

<template>
  <Teleport to="#header-controls">
    <Button type="button" :disabled="busy" aria-haspopup="dialog" @click="setup()">
      <HugeiconsIcon :icon="PlusSignIcon" data-icon="inline-start" aria-hidden="true" />New agent
    </Button>
  </Teleport>
  <AgentForm
    v-if="adding"
    name="New agent"
    :start="adding"
    :runtimes="list.runtimes"
    :gaps="list.gaps"
    :roles="list.roles"
    :connections="connections.map((entry) => entry.name)"
    :models="models"
    :harness-models="harnessModels"
    submit="Add"
    :error="error"
    :busy="busy"
    @save="add($event)"
    @cancel="adding = null"
  />
  <SectionCard
    v-if="installed"
    key="local-harnesses"
    heading="local-harnesses"
    title="Local harnesses"
    description="Coding tools found on the machine running Factory. Connections and models are configured separately."
  >
    <div class="grid gap-4 md:grid-cols-2">
      <div
        v-for="runtime in list.runtimes"
        :key="runtime"
        class="bg-card flex flex-wrap items-center justify-between gap-3 rounded-lg p-4"
      >
        <div class="grid gap-1">
          <div class="flex flex-wrap items-center gap-2">
            <h3 class="text-sm font-medium">{{ harnessLabels[runtime] ?? runtime }}</h3>
            <Badge variant="secondary">{{
              installed[runtime] ? 'Installed' : 'Unavailable'
            }}</Badge>
          </div>
          <p class="text-muted-foreground text-sm">
            {{ configured[runtime]?.length ?? 0 }}
            {{ configured[runtime]?.length === 1 ? 'agent' : 'agents' }} configured
          </p>
          <p
            v-if="runtime === 'codex' && installed[runtime] && !installed.srt"
            class="text-muted-foreground text-sm"
          >
            Install the sandbox runtime before starting Codex.
          </p>
        </div>
        <Button
          v-if="installed[runtime]"
          :disabled="busy"
          aria-haspopup="dialog"
          type="button"
          variant="outline"
          size="sm"
          @click="setup(runtime)"
        >
          {{ configured[runtime]?.length ? 'Add another' : 'Set up' }}
          {{ harnessLabels[runtime] ?? runtime }} agent
        </Button>
        <ul v-if="configured[runtime]?.length" class="grid min-w-0 w-full grid-cols-1 gap-2">
          <li
            v-for="agent in configured[runtime]"
            :key="agent.name"
            class="flex min-w-0 items-center justify-between gap-3"
          >
            <div class="min-w-0">
              <p class="wrap-anywhere text-sm font-medium">{{ agent.name }}</p>
              <p class="text-muted-foreground wrap-anywhere text-sm">
                {{ agent.model || 'Harness default' }} · {{ agent.connection || 'Harness login' }}
              </p>
            </div>
            <EditDialogButton
              variant="ghost"
              size="sm"
              :aria-label="`Edit ${agent.name}`"
              :blocked="editBlock"
              @edit="emit('edit', agent.name)"
              >Edit</EditDialogButton
            >
          </li>
        </ul>
      </div>
      <div v-if="installed.pi" class="bg-card grid gap-1 rounded-lg p-4">
        <h3 class="text-sm font-medium">Pi</h3>
        <p class="text-muted-foreground text-sm">Installed. Factory has no Pi run adapter yet.</p>
      </div>
      <div v-if="installed.fm" class="bg-card grid gap-1 rounded-lg p-4">
        <h3 class="text-sm font-medium">Apple Foundation Models</h3>
        <p class="text-muted-foreground text-sm">
          Local model CLI installed. Agent dispatch is unavailable.
        </p>
      </div>
    </div>
  </SectionCard>
</template>
