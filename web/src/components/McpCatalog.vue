<script setup lang="ts">
import { computed } from 'vue'
import { Select, SelectItem } from '@/components/ui/select'
import { Field, FieldLabel, FieldDescription } from '@/components/ui/field'

const props = defineProps<{ url: string; busy: boolean }>()
const emit = defineEmits<{ pick: [provider: { name: string; url: string }] }>()
const providers = [
  ['Microsoft Learn', 'https://learn.microsoft.com/api/mcp', 'Public documentation'],
  ['OpenAI Docs', 'https://developers.openai.com/mcp', 'Public documentation'],
  ['GitHub', 'https://api.githubcopilot.com/mcp/', 'Requires GitHub authorization'],
  ['Slack', 'https://mcp.slack.com/mcp', 'Requires a registered Slack app'],
  ['Figma', 'https://mcp.figma.com/mcp', 'Figma must approve the client'],
] as const
const selected = computed(() => providers.find(([, url]) => url === props.url))
function pick(value: string | number) {
  const [name, url] = providers.find(([name]) => name === value) ?? ['', '']
  emit('pick', { name, url })
}
</script>
<template>
  <Field>
    <FieldLabel id="mcp-preset-label" for="mcp-preset">Server preset</FieldLabel>
    <Select
      id="mcp-preset"
      aria-labelledby="mcp-preset-label"
      :disabled="busy"
      class="w-full"
      :model-value="selected?.[0] ?? ''"
      aria-describedby="mcp-preset-help"
      @update:model-value="pick($event)"
    >
      <SelectItem value="">Custom server</SelectItem>
      <SelectItem v-for="[name] in providers" :key="name" :value="name">{{ name }}</SelectItem>
    </Select>
    <FieldDescription id="mcp-preset-help">{{
      selected?.[2] ?? 'Choose a preset to fill in the name and URL, or enter your own.'
    }}</FieldDescription>
  </Field>
</template>
