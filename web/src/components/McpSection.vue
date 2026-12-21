<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import JiraSite from './JiraSite.vue'
import AtlassianManual from './AtlassianManual.vue'
import { FieldError, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { ask, post } from '@/lib/actions'
import { refusalText } from '@/lib/notice'
import { useRouter, useRoute } from 'vue-router'
import { confirm } from '@/lib/confirm'
import CustomMcp from './CustomMcp.vue'
import SectionCard from './SectionCard.vue'

interface Settings {
  site: string
  site_locked: boolean
  repository: string
  personal: boolean
  token_set: boolean
  oauth: boolean
  sites: string[]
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
const router = useRouter()
const route = useRoute()
const loginError = ref('')
async function login(
  action: 'connect' | 'complete' | 'disconnect' | 'select' | 'site',
  data: Record<string, string> = {},
) {
  if (busy.value) return
  if (
    action === 'disconnect' &&
    !(await confirm(
      'Forget the local OAuth connection? Manual API tokens are kept. Revoke the grant in Atlassian account settings if needed.',
      { title: 'Disconnect Atlassian', verb: 'Disconnect' },
    ))
  )
    return
  busy.value = action
  loginError.value = ''
  error.value = ''
  try {
    if (action === 'connect') {
      const { url: destination } = await post<{ url: string }>(endpoint + '/connect', {})
      const target = new URL(destination)
      if (target.origin !== 'https://auth.atlassian.com' || target.pathname !== '/authorize')
        throw new Error('Unexpected Atlassian sign-in destination.')
      sessionStorage.setItem('factory-atlassian-state', target.searchParams.get('state') ?? '')
      window.location.assign(destination)
      return
    }
    await post(endpoint + '/' + action, data)
    clearPreview()
    available.value = undefined
    history.value = []
    settings.value = await ask<Settings>(endpoint)
  } catch (reason) {
    loginError.value = refusalText(reason)
  } finally {
    busy.value = ''
  }
}
onMounted(async () => {
  const { code, state, error: denied } = route.query
  if (code || denied || state) {
    await router.replace('/agents?tab=mcp')
    const expected = sessionStorage.getItem('factory-atlassian-state')
    sessionStorage.removeItem('factory-atlassian-state')
    if (!expected || state !== expected || typeof code !== 'string' || denied) {
      loginError.value = 'Atlassian sign-in was cancelled or expired. Connect again.'
    } else {
      await login('complete', { code, state: expected })
      if (settings.value) return
    }
  }
  await run('load')
})
</script>

<template>
  <div
    class="page-wide **:data-[section-content]:grid **:data-[section-content]:gap-3 **:data-[section-content]:grid-cols-1 grid min-w-0 grid-cols-1 gap-6 text-sm"
  >
    <SectionCard
      class="rounded-xl border bg-card p-4 shadow-xs sm:p-5"
      heading="mcp-heading"
      title="Atlassian MCP"
    >
      <template #action>
        <Button
          v-if="settings && ready"
          key="test"
          type="button"
          :disabled="!ready || !!busy"
          @click="run('check')"
          >{{ busy === 'check' ? 'Checking…' : 'Test connection' }}</Button
        >
        <Button
          v-else-if="settings && !settings.oauth"
          key="connect"
          type="button"
          :disabled="!!busy"
          @click="login('connect')"
          >{{ busy === 'connect' ? 'Connecting…' : 'Connect Jira' }}</Button
        >
        <Button v-else-if="error" key="retry" type="button" @click="run('load')">Retry</Button>
      </template>
      <FieldError v-if="loginError">{{ loginError }}</FieldError>
      <output v-if="busy === 'complete'" aria-label="Atlassian sign-in"
        >Checking your sites…</output
      >
      <output v-if="busy === 'load'" aria-label="MCP settings status">Reading MCP settings…</output>
      <div v-if="settings" class="grid min-w-0 gap-3">
        <div class="flex flex-wrap items-center gap-2">
          <Badge :variant="ready ? 'info' : 'warning'">{{
            ready ? 'Configured' : 'Setup needed'
          }}</Badge>
          <strong v-if="settings.oauth && settings.site" class="break-all"
            >https://{{ settings.site }}</strong
          >
          <span v-if="settings.oauth" class="text-muted-foreground">Signed in with Atlassian</span>
          <span v-else class="text-muted-foreground"
            >{{ settings.personal ? 'Personal' : 'Service account' }} token
            {{ settings.token_set ? 'stored' : 'missing' }}</span
          >
        </div>
        <JiraSite
          v-if="!settings.oauth"
          :key="settings.site"
          :site="settings.site"
          :busy="busy"
          :locked="!!settings.site_locked"
          @save="login('site', { site: $event })"
        />
        <p v-if="!settings.oauth">
          Sign in with Atlassian to read Jira and Confluence. Approve access in your browser on the
          Factory host.
        </p>
        <div v-if="settings.oauth" class="flex flex-wrap items-center gap-2">
          <template v-if="settings.sites.length > 1">
            <span>Choose a site</span>
            <Button
              v-for="host in settings.sites"
              :key="host"
              type="button"
              variant="outline"
              :disabled="!!busy || settings.site === host"
              @click="login('select', { site: host })"
              >{{ host }}</Button
            >
          </template>
          <Button type="button" variant="outline" :disabled="!!busy" @click="login('disconnect')"
            >Disconnect</Button
          >
        </div>
        <Button
          v-if="ready && !settings.oauth"
          variant="outline"
          type="button"
          :disabled="!!busy"
          @click="login('connect')"
          >Connect Jira with OAuth</Button
        >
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
        <AtlassianManual v-if="!settings.oauth" />
      </div>
      <FieldError v-if="error && history[0]?.label !== 'Document preview'" key="field-error-2">{{
        error
      }}</FieldError>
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
    <CustomMcp />
  </div>
</template>
