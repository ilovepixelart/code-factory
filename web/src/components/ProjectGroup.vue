<script setup lang="ts">
import { FieldError } from '@/components/ui/field'
import { computed, ref } from 'vue'
import { load, save } from '@/lib/storage'
import { act, ask } from '@/lib/actions'
import { confirm } from '@/lib/confirm'
import { refusalText } from '@/lib/notice'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { Input } from '@/components/ui/input'
import { Checkbox } from '@/components/ui/checkbox'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
const { primary, repositories } = defineProps<{ primary: string; repositories: string[] }>()
const extra = defineModel<string[]>({ required: true })
const coordination = defineModel<{ primary_first: boolean; scopes: Record<string, string> }>(
  'coordination',
  { required: true },
)
function scope(repo: string, text: string) {
  coordination.value = {
    ...coordination.value,
    scopes: { ...coordination.value.scopes, [repo]: text },
  }
}
const key = 'factory.projectGroups'
interface Group {
  name: string
  repos: string[]
}
const local = ref(load<Group[]>(key, []))
const shared = ref<Group[]>([])
const groups = computed(() => [
  ...shared.value,
  ...local.value.filter((g) => !shared.value.some((s) => s.name === g.name)),
])
const busy = ref(false)
const error = ref('')
async function refresh(open: boolean) {
  if (!open) return
  error.value = ''
  try {
    const found = await ask<Group[]>('/api/project-groups')
    if (Array.isArray(found)) shared.value = found
  } catch (e) {
    error.value = refusalText(e)
  }
}
const name = ref('')
const available = computed(() =>
  groups.value.filter(
    (g) => g.repos.includes(primary) && g.repos.every((repo) => repositories.includes(repo)),
  ),
)
function toggle(repo: string) {
  extra.value = extra.value.includes(repo)
    ? extra.value.filter((r) => r !== repo)
    : [...extra.value, repo]
}
async function update(group: string, remove = false) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    if (remove) {
      if (shared.value.some((item) => item.name === group)) {
        if (
          !(await confirm('Forget ' + group + ' for this workspace?', {
            title: 'Remove group',
            verb: 'Forget',
          }))
        )
          return
        await act('DELETE', '/api/project-groups?name=' + encodeURIComponent(group))
      } else {
        local.value = local.value.filter((g) => g.name !== group)
        save(key, local.value)
      }
    } else {
      await act('POST', '/api/project-groups', { name: group, repos: [primary, ...extra.value] })
      name.value = ''
    }
    await refresh(true)
  } catch (e) {
    error.value = refusalText(e)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <Collapsible class="grid gap-2" @update:open="refresh($event)">
    <CollapsibleTrigger as-child
      ><Button type="button" variant="outline">{{
        extra.length ? `Working across ${extra.length + 1} repositories` : 'Add repositories'
      }}</Button></CollapsibleTrigger
    >
    <CollapsibleContent class="grid gap-3 py-3 text-sm">
      <p>
        Each repository gets a ticket with this brief, its own budget and delivery settings. They
        can run in parallel. Verify setup below before creating tickets.
      </p>
      <FieldError v-if="error">{{ error }}</FieldError>
      <div v-for="group in available" :key="group.name" class="flex items-center justify-between">
        <Button
          type="button"
          size="sm"
          variant="secondary"
          @click="extra = group.repos.filter((repo) => repo !== primary)"
          >{{ group.name }} {{ shared.includes(group) ? '· Workspace' : '· This browser' }}</Button
        >
        <Button type="button" size="sm" variant="ghost" @click="update(group.name, true)"
          >Forget group</Button
        >
      </div>
      <div class="grid max-h-48 gap-2 overflow-auto">
        <div v-for="repo in repositories" :key="repo" class="flex items-center gap-2">
          <Checkbox
            :aria-label="'Include ' + repo"
            :disabled="repo === primary"
            :model-value="repo === primary || extra.includes(repo)"
            @update:model-value="toggle(repo)"
          />{{ repo }} {{ repo === primary ? '· Primary' : '' }}
        </div>
      </div>
      <template v-if="extra.length">
        <div class="flex items-start gap-2">
          <Checkbox
            aria-label="Primary first"
            :model-value="coordination.primary_first"
            @update:model-value="coordination = { ...coordination, primary_first: $event === true }"
          />
          <p>
            Wait for {{ primary }} to reach Review with passing checks before starting the other
            tickets automatically.
          </p>
        </div>
        <div v-for="repo in [primary, ...extra]" :key="repo" class="grid gap-1">
          <span>{{ repo }}</span>
          <Textarea
            :aria-label="'Scope for ' + repo"
            :model-value="coordination.scopes[repo] ?? ''"
            placeholder="Optional instructions for this repository"
            @update:model-value="scope(repo, String($event))"
          />
        </div>
      </template>
      <div v-if="extra.length" class="flex gap-2">
        <Input
          :model-value="name"
          aria-label="Group name"
          placeholder="Workspace group name"
          @update:model-value="name = String($event)"
        />
        <Button
          type="button"
          variant="outline"
          :disabled="busy || !name.trim() || groups.some((g) => g.name === name.trim())"
          @click="update(name.trim())"
          >Save group</Button
        >
      </div>
    </CollapsibleContent>
    <p v-if="extra.length" class="text-sm text-muted-foreground">
      {{ [primary, ...extra].join(' · ') }}
    </p>
  </Collapsible>
</template>
