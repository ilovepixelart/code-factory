<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { FieldError, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { ask, post } from '@/lib/actions'
import { refusalText } from '@/lib/notice'
import SectionCard from './SectionCard.vue'

interface Settings {
  site: string
  repository: string
  personal: boolean
  token_set: boolean
}
interface Preview {
  kind: string
  key: string
  text: string
  truncated: boolean
}
const endpoint = '/api/integrations/atlassian'
const tools = [
  { name: 'Jira issues', id: 'getJiraIssue' },
  { name: 'Confluence pages', id: 'getConfluenceContent' },
]
const settings = ref<Settings>()
const available = ref<string[]>()
const ready = computed(() => Boolean(settings.value?.site && settings.value.token_set))
const busy = ref('')
const error = ref('')
const url = ref('')
const preview = ref<Preview>()
const history = ref<{ label: string; elapsed: number; ok: boolean }[]>([])
async function run(action: 'load' | 'check' | 'preview') {
  if (busy.value) return
  busy.value = action
  error.value = ''
  const start = performance.now()
  try {
    if (action === 'load') {
      settings.value = await ask<Settings>(endpoint)
    } else if (action === 'check') {
      available.value = undefined
      available.value = await post<string[]>(endpoint + '/check', {})
    } else {
      preview.value = undefined
      preview.value = await post<Preview>(endpoint + '/preview', { url: url.value.trim() })
    }
  } catch (reason) {
    error.value = refusalText(reason)
  } finally {
    if (action !== 'load') {
      history.value.unshift({
        label: action === 'check' ? 'Tool discovery' : 'Document preview',
        elapsed: Math.round(performance.now() - start),
        ok: !error.value,
      })
      history.value.length = Math.min(history.value.length, 5)
    }
    busy.value = ''
  }
}
function clearPreview() {
  preview.value = undefined
  url.value = ''
}
onMounted(() => void run('load'))
</script>

<template>
  <div
    class="page-wide **:data-[section-content]:grid **:data-[section-content]:gap-3 **:data-[section-content]:grid-cols-1 grid min-w-0 grid-cols-1 gap-6 text-sm"
  >
    <SectionCard heading="mcp-heading" title="Atlassian MCP">
      <template #action>
        <Button
          v-if="settings"
          key="test"
          type="button"
          :disabled="!ready || !!busy"
          @click="run('check')"
          >{{ busy === 'check' ? 'Checking…' : 'Test connection' }}</Button
        >
        <Button v-else-if="error" key="retry" type="button" @click="run('load')">Retry</Button>
      </template>
      <output v-if="busy === 'load'" aria-label="MCP settings status">Reading MCP settings…</output>
      <div v-if="settings" class="grid min-w-0 gap-3">
        <div class="flex flex-wrap items-center gap-2">
          <Badge :variant="ready ? 'info' : 'warning'">{{
            ready ? 'Configured' : 'Setup needed'
          }}</Badge>
          <strong class="break-all">{{ settings.site || 'No site configured' }}</strong>
          <span class="text-muted-foreground"
            >{{ settings.personal ? 'Personal' : 'Service account' }} token
            {{ settings.token_set ? 'stored' : 'missing' }}</span
          >
        </div>
        <p v-if="settings.repository">
          Owners can preview any supported link. Runs in
          <strong>{{ settings.repository }}</strong> can read links on their current ticket.
        </p>
        <p v-else>Owner access only. Agent runs cannot use this connection.</p>
        <div class="divide-y rounded-lg border" aria-live="polite">
          <div
            v-for="tool in tools"
            :key="tool.id"
            class="flex flex-wrap items-center justify-between gap-2 p-3"
          >
            <div>
              <p class="font-medium">{{ tool.name }}</p>
              <code class="font-mono text-xs text-muted-foreground">{{ tool.id }}</code>
            </div>
            <Badge
              v-if="available"
              key="available"
              :variant="available.includes(tool.id) ? 'success' : 'warning'"
              >{{ available.includes(tool.id) ? 'Available' : 'Unavailable' }}</Badge
            >
            <Badge v-else key="initial" variant="outline">Read only</Badge>
          </div>
        </div>
        <p class="text-muted-foreground">
          Testing lists tools. Preview a link to verify access to a specific issue or page.
        </p>
        <Collapsible :default-open="!ready">
          <CollapsibleTrigger as-child
            ><Button type="button" variant="outline">Connection setup</Button></CollapsibleTrigger
          >
          <CollapsibleContent>
            <ol class="mt-3 grid list-decimal gap-3 pl-5 wrap-anywhere">
              <li>
                Enable API token access for Atlassian MCP. In the board’s <code>.env.local</code>,
                replace the example hostname with yours.
                <pre class="mt-2 rounded-md bg-muted p-3 font-mono text-xs whitespace-pre-wrap">
CODE_FACTORY_ATLASSIAN_SITE=acme.atlassian.net</pre>
              </li>
              <li>
                For a personal token, set <code>CODE_FACTORY_ATLASSIAN_EMAIL</code> to your account
                email. Leave it unset for a service account.
              </li>
              <li>
                Optionally set <code>CODE_FACTORY_ATLASSIAN_REPOSITORY</code> to one trusted
                repository name. Leave it unset for owner-only access.
              </li>
              <li>
                Run this on the Factory host and enter the token at the prompt.
                <pre class="mt-2 rounded-md bg-muted p-3 font-mono text-xs whitespace-pre-wrap">
uv run code-factory secret set ATLASSIAN_MCP_TOKEN</pre>
              </li>
              <li>Restart the board, reload this page and test the connection.</li>
            </ol>
          </CollapsibleContent></Collapsible
        >
      </div>
      <FieldError v-if="error && history[0]?.label !== 'Document preview'">{{ error }}</FieldError>
    </SectionCard>
    <SectionCard v-if="ready" key="preview" heading="mcp-preview" title="Document preview">
      <form class="grid gap-2" @submit.prevent="run('preview')">
        <FieldLabel for="mcp-url">Jira issue or Confluence page URL</FieldLabel>
        <div class="flex flex-col gap-2 sm:flex-row">
          <Input
            id="mcp-url"
            v-model="url"
            aria-label="Jira issue or Confluence page URL"
            type="url"
            required
            maxlength="2048"
            :disabled="!!busy"
            :placeholder="'https://' + settings?.site + '/browse/ENG-42'"
            @input="preview = undefined"
          />
          <Button type="submit" :disabled="!url.trim() || !!busy">{{
            busy === 'preview' ? 'Reading…' : 'Preview'
          }}</Button>
        </div>
      </form>
      <FieldError v-if="error && history[0]?.label === 'Document preview'">{{ error }}</FieldError>
      <div v-if="preview" class="grid min-w-0 gap-2">
        <div class="flex items-center justify-between">
          <strong>{{ preview.kind }} · {{ preview.key }}</strong
          ><Button type="button" variant="outline" @click="clearPreview()">Clear preview</Button>
        </div>
        <pre
          class="max-h-96 overflow-auto rounded-lg bg-muted p-4 font-mono text-xs whitespace-pre-wrap wrap-anywhere"
          >{{ preview.text }}</pre>
        <p v-if="preview.truncated">Only the first 12,000 characters are shown.</p>
      </div>
    </SectionCard>
    <SectionCard
      v-if="history.length"
      key="history"
      heading="mcp-history"
      title="Recent checks in this tab"
    >
      <ol class="divide-y">
        <li v-for="(item, index) in history" :key="index" class="flex items-center gap-3 py-2">
          <span class="grow">{{ item.label }}</span
          ><span class="text-muted-foreground tabular-nums">{{ item.elapsed }} ms</span>
          <Badge :variant="item.ok ? 'success' : 'warning'">{{
            item.ok ? 'Completed' : 'Failed'
          }}</Badge>
        </li>
      </ol>
    </SectionCard>
  </div>
</template>
