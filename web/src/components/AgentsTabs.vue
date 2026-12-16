<script setup lang="ts">
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'

const { connections, mcp } = defineProps<{ connections: boolean; mcp: boolean }>()
const current = (on: boolean) => (on ? 'page' : undefined)
</script>

<template>
  <Tabs
    :model-value="mcp ? 'mcp' : connections ? 'connections' : 'agents'"
    activation-mode="manual"
  >
    <TabsList aria-label="Show">
      <TabsTrigger value="agents" as-child>
        <RouterLink to="/agents" :aria-current="current(!connections && !mcp)">Agents</RouterLink>
      </TabsTrigger>
      <TabsTrigger value="connections" as-child>
        <RouterLink to="/agents?tab=connections" :aria-current="current(connections)"
          >Connections</RouterLink
        >
      </TabsTrigger>
      <TabsTrigger value="mcp" as-child>
        <RouterLink to="/agents?tab=mcp" :aria-current="current(mcp)">MCP</RouterLink>
      </TabsTrigger>
    </TabsList>
  </Tabs>
</template>
