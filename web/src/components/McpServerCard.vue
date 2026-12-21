<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { Button } from '@/components/ui/button'
import McpServerSettings from './McpServerSettings.vue'
import { Textarea } from '@/components/ui/textarea'
import { FieldLabel, FieldError } from '@/components/ui/field'
import { act, post } from '@/lib/actions'
import { confirm } from '@/lib/confirm'
import { refusalText } from '@/lib/notice'
import { Badge } from '@/components/ui/badge'
import McpPermissions from './McpPermissions.vue'
import { base, type Connection } from './mcpConfig'
const props = defineProps<{ server: Connection; inspectOnMount: boolean }>()
const emit = defineEmits<{ removed: []; updated: [value: Connection] }>()
const editing = ref(false)
const expanded = ref(false)
const available = ref<number>()
interface Tool {
  name: string
  description: string
  fingerprint: string
  arguments: string
}
const busy = ref(false)
const error = ref('')
const tools = ref<Tool[]>()
const tool = ref<Tool>()
const args = ref('{}')
const refresh = ref(0)
const permission = ref<'ask' | 'allow' | 'block'>('ask')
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

async function inspect() {
  expanded.value = true
  tools.value = undefined
  available.value = undefined
  choose()
  tools.value = await post<Tool[]>(base + '/' + props.server.id + '/tools', {})
  available.value = tools.value.length
}
function edit() {
  error.value = ''
  editing.value = true
}
async function save(changes: Pick<Connection, 'name' | 'timeout_seconds'>) {
  if (busy.value || !editing.value) return
  await perform(() => configure(changes.name, changes.timeout_seconds, props.server.enabled))
  if (!error.value) editing.value = false
}
async function configure(name: string, timeout_seconds: number, enabled: boolean) {
  const updated = await post<Connection>(base + '/' + props.server.id + '/settings', {
    name,
    timeout_seconds,
    enabled,
  })
  if (!updated.enabled) {
    expanded.value = false
    available.value = undefined
    tools.value = undefined
    choose()
  }
  emit('updated', updated)
}
async function remove() {
  const server = props.server
  if (
    !(await confirm(
      'Remove ' + server.url + ' from Factory? Its separately stored credential is kept.',
      { title: 'Remove MCP server', verb: 'Remove' },
    ))
  )
    return
  await act('DELETE', base + '/' + server.id)
  emit('removed')
}
async function invoke() {
  const server = props.server
  const current = tool.value
  if (!current || permission.value === 'block') return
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

onMounted(() => {
  if (props.inspectOnMount && props.server.enabled) void perform(inspect)
})
</script>
<template>
  <article
    class="grid min-w-0 gap-4 rounded-xl border bg-card p-4 shadow-xs sm:p-5"
    :aria-labelledby="'mcp-title-' + server.id"
  >
    <div class="flex flex-wrap items-start justify-between gap-3">
      <div class="grid min-w-0 flex-1 gap-1">
        <div class="flex flex-wrap items-center gap-2">
          <h3 :id="'mcp-title-' + server.id" class="font-medium wrap-anywhere">
            {{ server.name }}
          </h3>
          <Badge
            :variant="!server.enabled ? 'secondary' : available !== undefined ? 'info' : 'outline'"
            >{{
              !server.enabled
                ? 'Disabled'
                : available === undefined
                  ? 'Enabled'
                  : available + ' tools'
            }}</Badge
          >
        </div>
        <p class="text-muted-foreground wrap-anywhere">{{ server.url }}</p>
        <p class="text-muted-foreground">
          {{ server.url.startsWith('https://') ? 'Streamable HTTP' : 'Docker stdio' }} ·
          {{ server.timeout_seconds }}s timeout
        </p>
      </div>
      <div class="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          :disabled="busy"
          aria-haspopup="dialog"
          @click="edit()"
          >Edit <span class="sr-only">{{ server.name }}</span></Button
        >
        <Button
          type="button"
          variant="outline"
          :disabled="busy"
          @click="perform(() => configure(server.name, server.timeout_seconds, !server.enabled))"
          >{{ !server.enabled ? 'Enable' : 'Disable' }}</Button
        >
        <Button
          type="button"
          variant="secondary"
          :disabled="busy || !server.enabled"
          @click="perform(inspect)"
          >Inspect tools</Button
        >
        <Button type="button" variant="ghost" :disabled="busy" @click="perform(remove)"
          >Remove <span class="sr-only">{{ server.name }}</span></Button
        >
      </div>
    </div>
    <McpServerSettings
      v-if="editing"
      :server="server"
      :busy="busy"
      :error="error"
      @save="save($event)"
      @cancel="editing = false"
    />
    <template v-if="expanded">
      <Button
        type="button"
        class="justify-self-start"
        variant="ghost"
        :disabled="busy"
        @click="expanded = false"
        >Hide tools</Button
      >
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
        <FieldLabel :for="'mcp-args-' + server.id">Arguments (JSON)</FieldLabel>
        <Textarea
          :id="'mcp-args-' + server.id"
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

    <output v-if="busy && !editing" aria-label="MCP activity">Working…</output>
    <FieldError v-if="error && !editing">{{ error }}</FieldError>
  </article>
</template>
