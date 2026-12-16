<script setup lang="ts">
import { ref } from 'vue'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { FieldLabel, FieldError } from '@/components/ui/field'
import { parseConfig, type Draft } from './mcpConfig'
import McpCatalog from './McpCatalog.vue'
const props = defineProps<{ busy: boolean }>()
const emit = defineEmits<{ save: [draft: Draft] }>()
const name = ref('')
const url = ref('')
const seconds = ref('25')
const enabled = ref(true)
const mode = ref<'HTTPS' | 'Docker stdio' | 'JSON'>('HTTPS')
const modes = ['HTTPS', 'Docker stdio', 'JSON'] as const
const raw = ref('')
const error = ref('')
function pick(provider: { name: string; url: string }) {
  mode.value = 'HTTPS'
  name.value = provider.name
  url.value = provider.url
  error.value = ''
}
function fields() {
  return JSON.stringify(
    {
      name: name.value,
      url: mode.value === 'Docker stdio' ? 'docker://' + url.value.trim() : url.value,
      enabled: enabled.value,
      timeout_seconds: Number(seconds.value),
    },
    null,
    2,
  )
}
function change(next: typeof mode.value) {
  if (next === mode.value) return
  if (next === 'JSON') raw.value = fields()
  else if (mode.value === 'JSON') {
    try {
      const config = parseConfig(raw.value)
      name.value = config.name
      seconds.value = String(config.timeout_seconds)
      enabled.value = config.enabled
      url.value =
        config.url.startsWith('docker://') === (next === 'Docker stdio')
          ? config.url.replace(/^docker:\/\//, '')
          : ''
    } catch {
      url.value = ''
    }
  } else url.value = ''
  mode.value = next
  error.value = ''
}
function save() {
  error.value = ''
  try {
    const config = parseConfig(mode.value === 'JSON' ? raw.value : fields())
    if (mode.value === 'HTTPS' && !config.url.startsWith('https://'))
      throw new Error('Choose Docker stdio for a local image.')
    emit('save', config)
  } catch (reason) {
    if (reason instanceof SyntaxError) error.value = 'Enter valid JSON.'
    else error.value = reason instanceof Error ? reason.message : 'Invalid configuration.'
  }
}
</script>
<template>
  <div class="grid min-w-0 gap-5 rounded-xl border bg-card p-4 sm:p-5">
    <div class="grid gap-2">
      <h3 class="font-medium">Start from a preset</h3>
      <McpCatalog @pick="pick($event)" />
    </div>
    <form class="grid min-w-0 gap-3 border-t pt-4" @submit.prevent="save()">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h3 class="font-medium">Custom MCP configuration</h3>
        <div class="flex flex-wrap gap-1 rounded-lg bg-muted p-1">
          <Button
            v-for="item in modes"
            :key="item"
            type="button"
            :variant="mode === item ? 'secondary' : 'ghost'"
            :aria-pressed="mode === item"
            @click="change(item)"
            >{{ item }}</Button
          >
        </div>
      </div>
      <template v-if="mode === 'JSON'">
        <FieldLabel for="mcp-json">Server configuration (JSON)</FieldLabel>
        <Textarea
          id="mcp-json"
          aria-label="Server configuration (JSON)"
          class="font-mono"
          :model-value="raw"
          rows="8"
          maxlength="4000"
          @update:model-value="raw = String($event)"
        />
        <p class="text-muted-foreground">
          One Factory server per object. Store tokens separately on the Factory host.
        </p>
      </template>
      <template v-else>
        <FieldLabel for="mcp-name">Name</FieldLabel>
        <Input
          id="mcp-name"
          aria-label="Name"
          required
          maxlength="64"
          placeholder="Team documentation"
          :model-value="name"
          @update:model-value="name = String($event)"
        />
        <FieldLabel for="server-url">{{
          mode === 'HTTPS' ? 'MCP server URL' : 'Installed Docker image ID'
        }}</FieldLabel>
        <Input
          id="server-url"
          :aria-label="mode === 'HTTPS' ? 'MCP server URL' : 'Installed Docker image ID'"
          required
          maxlength="512"
          :placeholder="mode === 'HTTPS' ? 'https://example.com/mcp' : 'sha256:…'"
          :model-value="url"
          @update:model-value="url = String($event)"
        />
        <p class="text-muted-foreground">
          {{
            mode === 'HTTPS'
              ? 'Streamable HTTP over public HTTPS. Add an optional bearer token on the host after saving.'
              : 'Use the full ID of a trusted image. Inspection runs its default command without network access or host mounts.'
          }}
        </p>
        <FieldLabel for="mcp-timeout">Request timeout in seconds</FieldLabel>
        <Input
          id="mcp-timeout"
          aria-label="Request timeout in seconds"
          class="w-28"
          type="number"
          required
          min="1"
          max="120"
          :model-value="seconds"
          @update:model-value="seconds = String($event)"
        />
        <Button
          type="button"
          variant="outline"
          class="justify-self-start"
          :aria-pressed="enabled"
          @click="enabled = !enabled"
          >{{ enabled ? 'Enabled on save' : 'Disabled on save' }}</Button
        >
      </template>
      <Button type="submit" class="justify-self-start" :disabled="props.busy">{{
        mode === 'JSON' ? 'Save configuration' : enabled ? 'Add and inspect' : 'Save disabled'
      }}</Button>
      <p v-if="mode === 'JSON'" class="text-muted-foreground">
        Saving an enabled server starts tool discovery.
      </p>
      <FieldError v-if="error">{{ error }}</FieldError>
    </form>
  </div>
</template>
