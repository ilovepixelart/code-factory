<script setup lang="ts">
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'

const { connections, mcp, skills } = defineProps<{
  connections: boolean
  mcp: boolean
  skills?: boolean
}>()
const current = (on: boolean) => (on ? 'page' : undefined)
</script>

<template>
  <Tabs
    :model-value="skills ? 'skills' : mcp ? 'mcp' : connections ? 'connections' : 'agents'"
    activation-mode="manual"
  >
    <TabsList aria-label="Show" class="max-sm:h-auto! max-sm:w-full max-sm:flex-wrap">
      <TabsTrigger value="agents" as-child>
        <RouterLink to="/agents" :aria-current="current(!connections && !mcp && !skills)"
          >Agents</RouterLink
        >
      </TabsTrigger>
      <TabsTrigger value="connections" as-child>
        <RouterLink to="/agents?tab=connections" :aria-current="current(connections)"
          >Connections</RouterLink
        >
      </TabsTrigger>
      <TabsTrigger value="mcp" as-child>
        <RouterLink to="/agents?tab=mcp" :aria-current="current(mcp)">MCP</RouterLink>
      </TabsTrigger>
      <TabsTrigger value="skills" as-child>
        <RouterLink to="/agents?tab=skills" :aria-current="current(skills === true)"
          >Skills</RouterLink
        >
      </TabsTrigger>
    </TabsList>
  </Tabs>
</template>
