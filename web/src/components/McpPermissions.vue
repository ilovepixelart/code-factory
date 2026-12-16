<script setup lang="ts">
import { ref, watch, computed } from 'vue'
import { Button } from '@/components/ui/button'
import { FieldLabel, FieldError } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { ask, post } from '@/lib/actions'
import { confirm } from '@/lib/confirm'
import { refusalText } from '@/lib/notice'

interface Rule {
  name: string
  fingerprint: string
  mode: 'ask' | 'allow' | 'block'
  repository: string
  agent: string
}
interface Controls {
  rules: Record<string, Rule>
  usage: { calls: number; failures: number; elapsed_ms: number; characters: number }
}
const props = defineProps<{
  id: string
  url: string
  tool?: { name: string; fingerprint: string } | undefined
  refresh: number
}>()
const emit = defineEmits<{ decision: [mode: Rule['mode']] }>()
const endpoint = computed(() => '/api/integrations/mcp/' + props.id + '/controls')
const data = ref<Controls>()
const mode = ref<Rule['mode']>('ask')
const agent = ref('')
const repository = ref('')
const error = ref('')
const busy = ref(false)
const price = ref('')
const stats = computed(() => data.value?.usage)
const tokens = computed(() => Math.ceil((stats.value?.characters ?? 0) / 4))
const options = [
  { id: 'ask', name: 'Ask each time' },
  { id: 'allow', name: 'Always allow' },
  { id: 'block', name: 'Block' },
] as const
const current = computed(() => (props.tool ? data.value?.rules[props.tool.name] : undefined))
const stale = computed(() => current.value && current.value.fingerprint !== props.tool?.fingerprint)
function apply() {
  const saved = current.value
  mode.value = stale.value ? 'block' : (saved?.mode ?? 'ask')
  repository.value = saved?.repository ?? ''
  agent.value = saved?.agent ?? ''
  emit('decision', mode.value)
}
watch(() => [props.tool, data.value], apply, { immediate: true })
watch(
  () => [props.id, props.refresh],
  async (_, __, onCleanup) => {
    const abort = new AbortController()
    onCleanup(() => {
      abort.abort()
    })
    try {
      data.value = await ask<Controls>(endpoint.value, abort.signal)
    } catch (reason) {
      if (!abort.signal.aborted) error.value = refusalText(reason)
    }
  },
  { immediate: true },
)
async function save() {
  if (!props.tool) return
  const destination = endpoint.value
  const rule: Rule = {
    name: props.tool.name,
    fingerprint: props.tool.fingerprint,
    mode: mode.value,
    repository: mode.value === 'allow' ? repository.value.trim() : '',
    agent: mode.value === 'allow' ? agent.value.trim() : '',
  }
  if (!!rule.agent !== !!rule.repository) {
    error.value = 'Enter both a repository and an agent, or leave both empty.'
    return
  }
  const target = rule.agent ? rule.agent + ' in ' + rule.repository : 'the owner'
  if (
    rule.mode === 'allow' &&
    !(await confirm(
      'Allow ' +
        target +
        ' to call ' +
        rule.name +
        ' on ' +
        props.url +
        ' without another prompt? Calls can send data and make changes.',
      { title: 'Allow automatic calls', verb: 'Allow' },
    ))
  )
    return
  busy.value = true
  error.value = ''
  try {
    await post(destination, rule)
    const updated = await ask<Controls>(destination)
    if (destination === endpoint.value) data.value = updated
  } catch (reason) {
    error.value = refusalText(reason)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="grid gap-3">
    <div v-if="stats" class="grid gap-2 rounded-md bg-muted p-3">
      <div class="flex flex-wrap gap-4 tabular-nums">
        <span>{{ stats.calls }} requests</span><span>{{ stats.failures }} failed</span>
        <span>{{ Math.round(stats.elapsed_ms / Math.max(1, stats.calls)) }} ms average</span>
        <span>~{{ tokens }} result tokens</span>
      </div>
      <p class="text-muted-foreground">
        Includes discovery. Estimated at four characters per token. No payloads stored.
      </p>
      <div class="flex flex-wrap items-center gap-2">
        <FieldLabel :for="'mcp-rate-' + id">USD per million input tokens</FieldLabel>
        <Input
          :id="'mcp-rate-' + id"
          class="w-28"
          type="number"
          min="0"
          step="any"
          aria-label="USD per million input tokens"
          :model-value="price"
          @update:model-value="price = String($event)"
        />
        <span v-if="price && Number(price) >= 0"
          >Estimated input cost if all results enter context ${{
            ((Number(price) * tokens) / 1000000).toFixed(5)
          }}</span
        >
      </div>
    </div>
    <div v-if="tool" class="grid gap-2">
      <p class="font-medium">Permission for {{ tool.name }}</p>
      <p v-if="stale">Tool definition changed. Review and save a new decision before use.</p>
      <div class="flex flex-wrap gap-2">
        <Button
          v-for="item in options"
          :key="item.id"
          type="button"
          :variant="mode === item.id ? 'default' : 'outline'"
          :aria-pressed="mode === item.id"
          @click="mode = item.id"
          >{{ item.name }}</Button
        >
      </div>
      <template v-if="mode === 'allow'">
        <p>
          Leave both fields empty for owner access only. A matching agent can use any arguments
          across all tickets in the repository. This can include writes.
        </p>
        <FieldLabel :for="'grant-repo-' + id">Repository name</FieldLabel>
        <Input
          :id="'grant-repo-' + id"
          aria-label="Repository name"
          :model-value="repository"
          @update:model-value="repository = String($event)"
        />
        <FieldLabel :for="'grant-agent-' + id">Agent name</FieldLabel>
        <Input
          :id="'grant-agent-' + id"
          aria-label="Agent name"
          :model-value="agent"
          @update:model-value="agent = String($event)"
        />
      </template>
      <Button type="button" variant="outline" :disabled="busy" @click="save()"
        >Save permission</Button
      >
    </div>
    <FieldError v-if="error">{{ error }}</FieldError>
  </div>
</template>
