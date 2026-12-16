<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { FieldLabel, FieldError } from '@/components/ui/field'
import { act, ask, post } from '@/lib/actions'
import { confirm } from '@/lib/confirm'
import { refusalText } from '@/lib/notice'
import McpCatalog from './McpCatalog.vue'
import McpPermissions from './McpPermissions.vue'
import SectionCard from './SectionCard.vue'

interface Server {
  id: string
  name: string
  url: string
  credential: string
}
interface Tool {
  name: string
  description: string
  fingerprint: string
  arguments: string
}
const base = '/api/integrations/mcp'
const servers = ref<Server[]>([])
const name = ref('')
const url = ref('')
const adding = ref(false)
const busy = ref(false)
const error = ref('')
const selected = ref<Server>()
const tools = ref<Tool[]>()
const tool = ref<Tool>()
const args = ref('{}')
const refresh = ref(0)
const permission = ref<'ask' | 'allow' | 'block'>('ask')
function pick(provider: { name: string; url: string }) {
  name.value = provider.name
  url.value = provider.url
}
const result = ref('')
function choose(value?: Tool) {
  permission.value = 'ask'
  tool.value = value
  args.value = '{}'
  result.value = ''
  error.value = ''
}
async function perform(action: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await action()
  } catch (reason) {
    error.value = refusalText(reason)
  } finally {
    busy.value = false
  }
}
async function load() {
  servers.value = await ask<Server[]>(base)
}
async function add() {
  const server = await post<Server>(base, { name: name.value.trim(), url: url.value.trim() })
  servers.value.push(server)
  adding.value = false
  name.value = ''
  url.value = ''
  await inspect(server)
}
async function inspect(server: Server) {
  selected.value = server
  tools.value = undefined
  choose()
  tools.value = await post<Tool[]>(base + '/' + server.id + '/tools', {})
}
async function remove(server: Server) {
  if (
    !(await confirm(
      'Remove ' + server.url + ' from Factory? Its separately stored credential is kept.',
      { title: 'Remove MCP server', verb: 'Remove' },
    ))
  )
    return
  await act('DELETE', base + '/' + server.id)
  if (selected.value?.id === server.id) {
    selected.value = undefined
    choose()
  }
  servers.value = servers.value.filter((s) => s.id !== server.id)
}
async function invoke() {
  const server = selected.value
  const current = tool.value
  if (!server || !current || permission.value === 'block') return
  result.value = ''
  let input: unknown
  try {
    input = JSON.parse(args.value)
  } catch {
    input = null
  }
  if (!input || typeof input !== 'object' || Array.isArray(input)) {
    error.value = 'Enter a JSON object for the tool arguments.'
    return
  }
  if (
    permission.value !== 'allow' &&
    !(await confirm(
      'Send these arguments to ' +
        server.url +
        ' and run ' +
        current.name +
        '? This may change external data.',
      { title: 'Run external tool', verb: 'Run tool' },
    ))
  )
    return
  const response = await post<{ text: string }>(base + '/' + server.id + '/call', {
    name: current.name,
    fingerprint: current.fingerprint,
    automatic: permission.value === 'allow',
    arguments: input,
  })
  result.value = response.text
  refresh.value++
}
onMounted(() => void perform(load))
</script>

<template>
  <SectionCard heading="custom-mcp" title="Custom MCP servers" :count="servers.length">
    <template #action
      ><Button type="button" variant="outline" :disabled="busy" @click="adding = !adding">{{
        adding ? 'Cancel' : 'Add server'
      }}</Button></template
    >
    <p class="text-muted-foreground">
      Connect a trusted server. By default only the owner can run tools, with confirmation.
    </p>
    <form v-if="adding" class="grid gap-3 rounded-lg border p-4" @submit.prevent="perform(add)">
      <McpCatalog @pick="pick($event)" />
      <p>
        For local stdio, use docker://sha256: and the full ID of a trusted installed MCP image.
        Factory starts its default command without network, host mounts or credentials.
      </p>
      <FieldLabel for="mcp-name">Name</FieldLabel>
      <Input
        id="mcp-name"
        :model-value="name"
        aria-label="Name"
        required
        maxlength="64"
        placeholder="Documentation"
        @update:model-value="name = String($event)"
      />
      <FieldLabel for="server-url">MCP server URL</FieldLabel>
      <Input
        id="server-url"
        :model-value="url"
        aria-label="MCP server URL"
        required
        type="text"
        maxlength="512"
        placeholder="https://example.com/mcp"
        @update:model-value="url = String($event)"
      />
      <p>
        Use an HTTPS URL without credentials or query parameters, or a Docker image ID. Saving it
        requests the list of available tools.
      </p>
      <Button type="submit" :disabled="busy || !name.trim() || !url.trim()">Add and inspect</Button>
    </form>
    <div
      v-for="server in servers"
      :key="server.id"
      class="grid min-w-0 gap-3 rounded-lg border p-4"
    >
      <div class="flex flex-wrap items-center gap-2">
        <div class="min-w-0 grow wrap-anywhere">
          <strong>{{ server.name }}</strong>
          <p class="text-muted-foreground">{{ server.url }}</p>
        </div>
        <Button
          type="button"
          variant="outline"
          :disabled="busy"
          @click="perform(() => inspect(server))"
          >Inspect tools</Button
        >
        <Button
          type="button"
          variant="ghost"
          :disabled="busy"
          @click="perform(() => remove(server))"
          >Remove</Button
        >
      </div>
      <template v-if="server.id === selected?.id">
        <p v-if="server.url.startsWith('https://')" class="wrap-anywhere">
          Optional bearer token on the Factory host
          <code>uv run code-factory secret set {{ server.credential }}</code>
        </p>
        <div v-if="tools" class="flex flex-wrap gap-2">
          <span v-if="!tools.length">No tools advertised.</span>
          <Button
            v-for="item in tools"
            :key="item.name"
            type="button"
            :variant="item.name === tool?.name ? 'default' : 'outline'"
            :disabled="busy"
            @click="choose(item)"
            >{{ item.name }}</Button
          >
        </div>
        <McpPermissions
          v-if="tools"
          :id="server.id"
          :key="server.id"
          :url="server.url"
          :tool="tool"
          :refresh="refresh"
          @decision="permission = $event"
        />
        <form v-if="tool" class="grid min-w-0 gap-3" @submit.prevent="perform(invoke)">
          <p class="wrap-anywhere">{{ tool.description }}</p>
          <pre
            class="max-h-44 overflow-auto rounded-md bg-muted p-3 font-mono text-xs whitespace-pre-wrap wrap-anywhere"
            >{{ tool.arguments }}</pre>
          <FieldLabel for="mcp-args">Arguments (JSON)</FieldLabel>
          <Textarea
            id="mcp-args"
            :model-value="args"
            aria-label="Arguments (JSON)"
            :disabled="busy"
            maxlength="12000"
            rows="4"
            @update:model-value="args = String($event)"
          />
          <Button type="submit" :disabled="busy || permission === 'block'">{{
            permission === 'allow' ? 'Run tool' : 'Review tool call'
          }}</Button>
          <pre
            v-if="result"
            class="max-h-96 overflow-auto rounded-md bg-muted p-3 font-mono text-xs whitespace-pre-wrap wrap-anywhere"
            >{{ result }}</pre>
        </form></template
      >
    </div>
    <output v-if="busy" aria-label="MCP activity">Contacting server…</output>
    <FieldError v-if="error">{{ error }}</FieldError>
    <Button v-if="error && !servers.length" type="button" variant="outline" @click="perform(load)"
      >Reload servers</Button
    >
  </SectionCard>
</template>
