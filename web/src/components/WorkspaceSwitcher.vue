<script setup lang="ts">
import { Button } from '@/components/ui/button'

function pairedWorkspace() {
  const meta = document.querySelector<HTMLMetaElement>('meta[name="factory-workspace"]')
  const match = /^(public|private):(\d{1,5})$/.exec(meta?.content ?? '')
  if (!match || window.location.hostname !== '127.0.0.1') return
  const port = Number(match[2])
  if (port < 1 || port > 65535 || port === Number(window.location.port)) return
  const peer = new URL('/', window.location.origin)
  peer.port = String(port)
  return { active: match[1], href: peer.href }
}
const workspace = pairedWorkspace()
const choices = [
  { id: 'private', name: 'Private' },
  { id: 'public', name: 'Public' },
]
</script>
<template>
  <nav
    v-if="workspace"
    aria-label="Workspace"
    class="grid grid-cols-2 gap-1 rounded-lg bg-sidebar-accent p-1 group-data-[collapsible=icon]:hidden"
  >
    <template v-for="choice in choices" :key="choice.id">
      <Button
        v-if="choice.id === workspace.active"
        key="button-1"
        as-child
        variant="secondary"
        size="sm"
        class="bg-background shadow-xs"
      >
        <span aria-current="true">{{ choice.name }}</span>
      </Button>
      <Button v-else key="button-2" as-child variant="ghost" size="sm">
        <a :href="workspace.href" rel="noreferrer">{{ choice.name }}</a>
      </Button>
    </template>
  </nav>
</template>
