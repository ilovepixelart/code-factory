<script setup lang="ts">
import { Folder01Icon, PlugSocketIcon, Rocket01Icon } from '@hugeicons/core-free-icons'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { computed, inject, ref, useId } from 'vue'
import { Button } from '@/components/ui/button'
import { Field, FieldError, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { ItemDescription, ItemGroup, ItemTitle } from '@/components/ui/item'
import { Progress } from '@/components/ui/progress'
import { Spinner } from '@/components/ui/spinner'
import RepositorySetupCheck from './RepositorySetupCheck.vue'
import FirstRunStep from './FirstRunStep.vue'
import SectionCard from './SectionCard.vue'
import { ask, post } from '../lib/actions'
import type { ConnectionList } from '../lib/connections'
import { NEW_TICKET } from '../lib/openTicket'
import { keys } from '../lib/queryKeys'

const uid = useId()

// An empty board's way to a working one: track a repository, connect a model, file the first
// ticket. Each step reads whether it is done from the board, so it ticks however it was done.
const client = useQueryClient()
const openNew = inject(NEW_TICKET, () => undefined)
const repositories = useQuery({
  queryKey: keys.repositories,
  queryFn: ({ signal }) => ask<string[]>('/api/repositories', signal),
})
const connections = useQuery({
  queryKey: keys.connections,
  queryFn: ({ signal }) => ask<ConnectionList>('/api/connections', signal),
})
const harnesses = useQuery({
  queryKey: keys.harnesses,
  queryFn: ({ signal }) => ask<Record<string, boolean>>('/api/harnesses', signal),
})
const installed = computed(() =>
  Object.entries({ claude: 'Claude Code', codex: 'Codex' })
    .filter(([key]) => harnesses.data.value?.[key])
    .map(([, name]) => name),
)
const probing = ref(false)
const probeMessage = ref('')
async function verifyHarness(runtime: string): Promise<void> {
  probing.value = true
  probeMessage.value = ''
  try {
    const value = await post<{ version: string }>(`/api/harnesses/${runtime}/verify`, {})
    probeMessage.value = `${runtime} ${value.version} started successfully.`
  } catch (error) {
    probeMessage.value = error instanceof Error ? error.message : String(error)
  } finally {
    probing.value = false
  }
}
const tracked = computed(() => (repositories.data.value ?? []).length > 0)
const connected = computed(() => (connections.data.value?.connections ?? []).length > 0)
// A provider connection is optional for locally authenticated harnesses.
const stepsDone = computed(() => Number(tracked.value))
const next = computed(() => (tracked.value ? 'file' : 'track'))

const path = ref('')
const refusal = ref('')
const sending = ref(false)

async function track(): Promise<void> {
  if (!path.value.trim() || sending.value) return
  sending.value = true
  refusal.value = ''
  try {
    await post('/api/repositories', { path: path.value.trim() })
    path.value = ''
    await client.invalidateQueries({ queryKey: keys.repositories })
    await client.invalidateQueries({ queryKey: keys.board })
  } catch (error) {
    refusal.value = error instanceof Error ? error.message : String(error)
  } finally {
    sending.value = false
  }
}
</script>

<template>
  <SectionCard heading="first-run-heading" title="Get started" :count="`${String(stepsDone)} of 2`">
    <template #toolbar>
      <Progress
        :model-value="(stepsDone / 2) * 100"
        :get-value-text="() => `${String(stepsDone)} of 2 steps complete`"
        aria-label="Setup progress"
      />
    </template>
    <ItemGroup class="gap-3" aria-label="Steps to get started">
      <FirstRunStep step="track" :done="tracked" :current="next === 'track'" :icon="Folder01Icon">
        <ItemTitle>Track a repository</ItemTitle>
        <ItemDescription v-if="tracked">{{ repositories.data.value?.join(', ') }}</ItemDescription>
        <div v-else-if="repositories.isError.value" class="grid justify-items-start gap-2">
          <FieldError>Factory could not load the repository list.</FieldError>
          <Button type="button" variant="secondary" @click="repositories.refetch()">Retry</Button>
        </div>
        <output v-else-if="repositories.isPending.value" aria-label="Repository loading status"
          >Loading repositories…</output
        >
        <form v-else class="mt-2 grid max-w-lg gap-4" @submit.prevent="track()">
          <Field :data-invalid="refusal ? true : undefined">
            <FieldLabel :for="`${uid}-repository`">Repository folder</FieldLabel>
            <Input
              :id="`${uid}-repository`"
              :model-value="path"
              placeholder="Local repository path"
              autocomplete="off"
              :aria-invalid="refusal ? true : undefined"
              :aria-describedby="refusal ? `${uid}-repository-error` : undefined"
              @update:model-value="path = String($event)"
            />
            <FieldError v-if="refusal" :id="`${uid}-repository-error`">{{ refusal }}</FieldError>
          </Field>
          <Button class="justify-self-start" type="submit" :disabled="sending || !path.trim()">
            <Spinner v-if="sending" data-icon="inline-start" />Track
          </Button>
        </form>
        <RepositorySetupCheck
          v-for="repository in repositories.data.value"
          :key="repository"
          :repository="repository"
        />
      </FirstRunStep>
      <FirstRunStep step="file" :done="false" :current="next === 'file'" :icon="Rocket01Icon">
        <ItemTitle>File your first ticket</ItemTitle>
        <ItemDescription v-if="!tracked">Track a repository to create a ticket.</ItemDescription>
        <Button
          type="button"
          :variant="next === 'file' ? 'default' : 'secondary'"
          class="mt-2 self-start"
          :disabled="!tracked"
          @click="openNew()"
          >New ticket</Button
        >
      </FirstRunStep>
      <FirstRunStep step="connect" :done="connected" :current="false" :icon="PlugSocketIcon">
        <ItemTitle>Choose how your agent runs (optional)</ItemTitle>
        <ItemDescription v-if="installed.length">
          Detected on the Factory machine: {{ installed.join(', ') }}.
        </ItemDescription>
        <div v-if="installed.length" class="flex flex-wrap gap-2">
          <Button
            v-for="name in installed"
            :key="name"
            type="button"
            variant="secondary"
            :disabled="probing"
            @click="verifyHarness(name === 'Codex' ? 'codex' : 'claude')"
            >Verify {{ name }} startup</Button
          >
        </div>
        <output v-if="probeMessage" aria-label="Connection check result" class="text-sm">{{
          probeMessage
        }}</output>
        <Button variant="secondary" class="mt-2 self-start" as-child>
          <RouterLink to="/agents">Manage coding agents</RouterLink>
        </Button>
        <ItemDescription
          >For a local model server, use Test model in the agent menu to verify its connection. Add
          a connection if it needs a model server.</ItemDescription
        >
        <Button v-if="!connected" variant="secondary" class="mt-2 self-start" as-child>
          <RouterLink :to="{ path: '/agents', query: { tab: 'connections' } }"
            >Open Connections</RouterLink
          >
        </Button>
      </FirstRunStep>
    </ItemGroup>
  </SectionCard>
</template>
