<script setup lang="ts">
import { computed, ref, useTemplateRef } from 'vue'
import { useMountedEditor } from '@/lib/overlayHistory'
import { useReturnFocus } from '@/lib/returnFocus'
import EditorDialog from './EditorDialog.vue'
import { Spinner } from '@/components/ui/spinner'
import { Switch } from '@/components/ui/switch'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { Field, FieldGroup, FieldLabel, FieldDescription } from '@/components/ui/field'
import { parseConfig, type Draft } from './mcpConfig'
import McpCatalog from './McpCatalog.vue'
const props = defineProps<{ busy: boolean; error?: string }>()
const emit = defineEmits<{ save: [draft: Draft]; cancel: [] }>()
const open = useMountedEditor(() => {
  emit('cancel')
})
useReturnFocus()
const nameField = useTemplateRef<InstanceType<typeof Input>>('nameField')
function focusName() {
  const input = nameField.value?.$el as HTMLInputElement | undefined
  input?.focus()
}
const name = ref('')
const url = ref('')
const seconds = ref('25')
const enabled = ref(true)
const modes = ['HTTPS', 'Docker stdio', 'JSON'] as const
type Mode = (typeof modes)[number]
const mode = ref<Mode>('HTTPS')
const action = computed(() => {
  if (mode.value === 'JSON') return 'Save configuration'
  return enabled.value ? 'Add and inspect' : 'Save disabled'
})
const raw = ref('')
const invalid = ref('')
function pick(provider: { name: string; url: string }) {
  mode.value = 'HTTPS'
  name.value = provider.name
  url.value = provider.url
  invalid.value = ''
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
function change(next: Mode) {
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
  invalid.value = ''
}
function save() {
  if (!open.value || props.busy) return
  invalid.value = ''
  try {
    const config = parseConfig(mode.value === 'JSON' ? raw.value : fields())
    if (mode.value === 'HTTPS' && !config.url.startsWith('https://'))
      throw new Error('Choose Docker stdio for a local image.')
    emit('save', config)
  } catch (reason) {
    if (reason instanceof SyntaxError) invalid.value = 'Enter valid JSON.'
    else invalid.value = reason instanceof Error ? reason.message : 'Invalid configuration.'
  }
}
</script>
<template>
  <EditorDialog
    v-model:open="open"
    title="Add MCP server"
    description="New tools require confirmation by default."
    :focus-field="focusName"
    :busy="busy"
    :error="invalid || props.error || ''"
    error-id="mcp-config-error"
    @submit="save()"
  >
    <fieldset :disabled="busy" class="min-w-0">
      <FieldGroup class="gap-4">
        <ToggleGroup
          type="single"
          orientation="horizontal"
          aria-label="Configuration format"
          variant="outline"
          size="sm"
          class="w-full"
          :disabled="busy"
          :model-value="mode"
          @update:model-value="$event && change($event as Mode)"
        >
          <ToggleGroupItem
            v-for="item in modes"
            :key="item"
            :value="item"
            class="min-w-0 flex-1 px-1"
            :class="
              mode === item
                ? 'z-10 ring-1 ring-foreground/80 bg-primary/10'
                : 'text-muted-foreground'
            "
            >{{ item }}</ToggleGroupItem
          >
        </ToggleGroup>
        <template v-if="mode === 'JSON'">
          <Field :data-invalid="invalid ? true : undefined">
            <FieldLabel id="mcp-json-label" for="mcp-json">Server configuration (JSON)</FieldLabel>
            <Textarea
              id="mcp-json"
              aria-labelledby="mcp-json-label"
              :model-value="raw"
              class="font-mono"
              rows="8"
              maxlength="4000"
              :aria-describedby="invalid ? 'mcp-json-help mcp-config-error' : 'mcp-json-help'"
              :aria-invalid="!!invalid"
              @update:model-value="raw = String($event)"
            />
            <FieldDescription id="mcp-json-help"
              >Enter one server per object. Keep tokens on the Factory host. Saving an enabled
              server starts tool discovery.</FieldDescription
            >
          </Field>
        </template>
        <template v-else>
          <McpCatalog v-if="mode === 'HTTPS'" :url="url" :busy="busy" @pick="pick($event)" />
          <Field>
            <FieldLabel id="mcp-name-label" for="mcp-name">Name</FieldLabel>
            <Input
              id="mcp-name"
              ref="nameField"
              aria-labelledby="mcp-name-label"
              :model-value="name"
              required
              maxlength="64"
              placeholder="Team documentation"
              autocomplete="off"
              @update:model-value="name = String($event)"
            />
          </Field>
          <Field>
            <FieldLabel id="server-url-label" for="server-url">{{
              mode === 'HTTPS' ? 'MCP server URL' : 'Installed Docker image ID'
            }}</FieldLabel>
            <Input
              id="server-url"
              aria-labelledby="server-url-label"
              :model-value="url"
              aria-describedby="server-url-help"
              required
              maxlength="512"
              :placeholder="mode === 'HTTPS' ? 'https://example.com/mcp' : 'sha256:…'"
              autocomplete="off"
              autocapitalize="none"
              :spellcheck="false"
              @update:model-value="url = String($event)"
            />
            <FieldDescription id="server-url-help">
              <template v-if="mode === 'HTTPS'"
                >Use public HTTPS. Set bearer tokens separately on the host.</template
              >
              <template v-else
                >Use the full ID of a trusted image. Inspection runs its default command without
                network access or host mounts.</template
              >
            </FieldDescription>
          </Field>
          <FieldGroup class="grid grid-cols-1 items-end gap-3 @sm/field-group:grid-cols-2">
            <Field>
              <FieldLabel id="mcp-timeout-label" for="mcp-timeout"
                >Request timeout in seconds</FieldLabel
              >
              <Input
                id="mcp-timeout"
                aria-labelledby="mcp-timeout-label"
                type="number"
                required
                min="1"
                max="120"
                :model-value="seconds"
                @update:model-value="seconds = String($event)"
              />
            </Field>
            <Field orientation="horizontal" class="min-h-9 justify-end max-sm:justify-start">
              <Switch id="mcp-enabled" v-model="enabled" :disabled="busy" />
              <FieldLabel for="mcp-enabled">Enable on save</FieldLabel>
            </Field>
          </FieldGroup>
        </template>
      </FieldGroup>
    </fieldset>
    <template #submit>
      <Button type="submit" :disabled="busy" :aria-busy="busy"
        ><Spinner v-if="busy" data-icon="inline-start" aria-hidden="true" />{{ action }}</Button
      >
    </template>
  </EditorDialog>
</template>
