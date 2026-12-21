<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { PlusSignIcon, Link01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Button } from '@/components/ui/button'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { ask, post } from '@/lib/actions'
import { failed, refusalText } from '@/lib/notice'
import ReadState from './ReadState.vue'
import McpServerCard from './McpServerCard.vue'
import McpEditor from './McpEditor.vue'
import SectionCard from './SectionCard.vue'
import { base, type Connection, type Draft } from './mcpConfig'
const servers = ref<Connection[]>()
const adding = ref(false)
const busy = ref(false)
const readError = ref('')
const error = ref('')
const newest = ref('')
async function load() {
  readError.value = ''
  try {
    servers.value = await ask<Connection[]>(base)
  } catch (reason) {
    readError.value = refusalText(reason)
  }
}
function open() {
  if (busy.value) return
  error.value = ''
  adding.value = true
}
async function add(draft: Draft) {
  if (busy.value || !servers.value || !adding.value) return
  busy.value = true
  error.value = ''
  try {
    const created = await post<Connection>(base, draft)
    newest.value = created.id
    servers.value.unshift(created)
    adding.value = false
  } catch (reason) {
    error.value = refusalText(reason)
    if (!adding.value) failed(error.value)
  } finally {
    busy.value = false
  }
}
onMounted(() => void load())
</script>
<template>
  <SectionCard
    heading="custom-mcp"
    title="Custom MCP servers"
    :count="servers?.length ?? null"
    :empty="servers?.length === 0"
  >
    <template #empty>
      <Empty>
        <EmptyHeader>
          <EmptyMedia variant="icon"
            ><HugeiconsIcon :icon="Link01Icon" aria-hidden="true"
          /></EmptyMedia>
          <EmptyTitle>No custom servers</EmptyTitle>
          <EmptyDescription
            >Start with a preset or add an HTTPS or Docker server. Tool calls require your
            confirmation by default.</EmptyDescription
          >
        </EmptyHeader>
      </Empty>
    </template>
    <template v-if="servers">
      <Teleport to="#header-controls">
        <Button type="button" aria-haspopup="dialog" :disabled="busy" @click="open()">
          <HugeiconsIcon :icon="PlusSignIcon" data-icon="inline-start" aria-hidden="true" />
          Add server
        </Button>
      </Teleport>
      <McpEditor
        v-if="adding"
        :busy="busy"
        :error="error"
        @save="add($event)"
        @cancel="adding = false"
      />
      <McpServerCard
        v-for="(server, index) in servers"
        :key="server.id"
        :server="server"
        :inspect-on-mount="server.id === newest"
        @updated="servers[index] = $event"
        @removed="servers.splice(index, 1)"
      />
    </template>
    <ReadState v-else what="MCP servers" :failed="readError" shape="list" @retry="load()" />
  </SectionCard>
</template>
