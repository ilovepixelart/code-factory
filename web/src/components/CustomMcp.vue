<script setup lang="ts">
import { ref, onMounted } from 'vue'
import { Button } from '@/components/ui/button'
import { FieldError } from '@/components/ui/field'
import { ask, post } from '@/lib/actions'
import { refusalText } from '@/lib/notice'
import McpServerCard from './McpServerCard.vue'
import McpEditor from './McpEditor.vue'
import SectionCard from './SectionCard.vue'
import { base, type Connection, type Draft } from './mcpConfig'
const servers = ref<Connection[]>([])
const adding = ref(false)
const busy = ref(false)
const error = ref('')
const newest = ref('')
async function sync(draft?: Draft) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (!draft) servers.value = await ask<Connection[]>(base)
    else {
      const created = await post<Connection>(base, draft)
      newest.value = created.id
      servers.value.unshift(created)
      adding.value = false
    }
  } catch (reason) {
    error.value = refusalText(reason)
  } finally {
    busy.value = false
  }
}
onMounted(() => void sync())
</script>
<template>
  <SectionCard heading="custom-mcp" title="Custom MCP servers" :count="servers.length">
    <template #action
      ><Button type="button" :disabled="busy" :aria-expanded="adding" @click="adding = !adding">{{
        adding ? 'Cancel' : 'Add server'
      }}</Button></template
    >
    <McpEditor v-if="adding" :busy="busy" @save="sync($event)" />
    <FieldError v-if="error">{{ error }}</FieldError>
    <Button v-if="error && !adding" type="button" variant="outline" @click="sync()"
      >Reload servers</Button
    >
    <p
      v-if="!servers.length && !adding && !busy"
      class="rounded-xl border border-dashed p-5 text-muted-foreground"
    >
      Choose a preset or add a custom HTTPS or Docker server. Tools require owner confirmation by
      default.
    </p>
    <McpServerCard
      v-for="(server, index) in servers"
      :key="server.id"
      :server="server"
      :inspect-on-mount="server.id === newest"
      @updated="servers[index] = $event"
      @removed="servers.splice(index, 1)"
    />
  </SectionCard>
</template>
