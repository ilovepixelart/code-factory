<script setup lang="ts">
import { Button } from '@/components/ui/button'
const emit = defineEmits<{ pick: [provider: { name: string; url: string }] }>()
const providers = [
  ['Microsoft Learn', 'https://learn.microsoft.com/api/mcp', 'Public documentation'],
  ['OpenAI Docs', 'https://developers.openai.com/mcp', 'Public documentation'],
  ['GitHub', 'https://api.githubcopilot.com/mcp/', 'Requires GitHub authorization'],
  ['Slack', 'https://mcp.slack.com/mcp', 'Requires a registered Slack app'],
  ['Figma', 'https://mcp.figma.com/mcp', 'Figma must approve the client'],
] as const
</script>
<template>
  <div class="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
    <div
      v-for="[name, url, note] in providers"
      :key="url"
      class="grid content-start gap-2 rounded-md border p-3"
    >
      <Button type="button" variant="outline" @click="emit('pick', { name, url })">{{
        name
      }}</Button>
      <p class="text-muted-foreground">{{ note }}</p>
    </div>
  </div>
</template>
