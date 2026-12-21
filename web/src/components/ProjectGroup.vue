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
const emit = defineEmits<{ primary: [name: string] }>()
function makePrimary(name: string) {
  const keep = [primary, ...extra.value].filter((item) => item !== name)
  extra.value = keep
  emit('primary', name)
}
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
  <Collapsible v-if="primary" class="grid gap-2" @update:open="refresh($event)">
    <CollapsibleTrigger as-child
      ><Button type="button" variant="outline" class="justify-between"
        >Saved repository groups</Button
      ></CollapsibleTrigger
    >
    <CollapsibleContent class="grid gap-3 py-3 text-sm">
      <p v-if="!available.length && !error">
        Choose multiple repositories and save the group to reuse it here.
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
    </CollapsibleContent>
  </Collapsible>
  <template v-if="extra.length">
    <p class="text-sm text-muted-foreground">
      Each repository gets a linked ticket with its own budget and delivery settings. Repositories
      run in parallel by default.
    </p>
    <div class="flex items-start gap-2">
      <Checkbox
        aria-label="Primary first"
        :model-value="coordination.primary_first"
        @update:model-value="coordination = { ...coordination, primary_first: $event === true }"
      />
      <p>
        Wait for {{ primary }} to reach Review with passing checks before starting the other tickets
        automatically.
      </p>
    </div>
    <div v-for="repo in [primary, ...extra]" :key="repo" class="grid gap-1">
      <div class="flex items-center justify-between gap-2 text-sm">
        <span class="break-all">{{ repo }}</span>
        <span v-if="repo === primary" class="text-muted-foreground">Primary</span>
        <Button v-else type="button" variant="ghost" size="xs" @click="makePrimary(repo)"
          >Make primary</Button
        >
      </div>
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
</template>
