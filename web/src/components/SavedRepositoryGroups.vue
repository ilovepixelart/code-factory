<script setup lang="ts">
import { computed, ref, useId } from 'vue'
import { act, ask } from '@/lib/actions'
import { confirm } from '@/lib/confirm'
import { refusalText } from '@/lib/notice'
import { load, save } from '@/lib/storage'
import { Button } from '@/components/ui/button'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { Field, FieldDescription, FieldError, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import DisclosureButton from './DisclosureButton.vue'

const { primary, repositories } = defineProps<{ primary: string; repositories: string[] }>()
const extra = defineModel<string[]>({ required: true })
const uid = useId()
const key = 'factory.projectGroups'
const endpoint = '/api/project-groups'
interface Group {
  name: string
  repos: string[]
}

function isGroup(value: unknown): value is Group {
  if (!value || typeof value !== 'object') return false
  if (!('name' in value && typeof value.name === 'string' && value.name.trim())) return false
  if (!('repos' in value && Array.isArray(value.repos))) return false
  return (
    value.repos.length >= 2 &&
    value.repos.every((r) => typeof r === 'string' && r.length > 0) &&
    new Set(value.repos).size === value.repos.length
  )
}

// Keep browser groups until the user forgets them. Workspace groups win name collisions.
const stored = load<unknown>(key, [])
const local = ref<unknown[]>(Array.isArray(stored) ? stored : [])
const shared = ref<Group[]>([])
const groups = computed(() => [
  ...shared.value,
  ...local.value.filter(isGroup).filter((g) => !shared.value.some((s) => s.name === g.name)),
])
const available = computed(() =>
  groups.value.filter(
    (g) => g.repos.includes(primary) && g.repos.every((repo) => repositories.includes(repo)),
  ),
)
const name = ref('')
const duplicate = computed(() => groups.value.some((g) => g.name === name.value.trim()))
const reading = ref(false)
const pending = ref('')
const busy = computed(() => reading.value || !!pending.value)
const canSave = computed(
  () =>
    !busy.value &&
    !!name.value.trim() &&
    !duplicate.value &&
    extra.value.length > 0 &&
    [primary, ...extra.value].every((repo) => repositories.includes(repo)),
)
const readError = ref('')
const writeError = ref('')
const status = ref('')

async function read() {
  if (reading.value) return
  reading.value = true
  readError.value = ''
  try {
    const found = await ask<unknown>(endpoint)
    if (Array.isArray(found) && found.every(isGroup)) shared.value = found
    else readError.value = 'Factory returned an invalid repository group list.'
  } catch (error) {
    readError.value = refusalText(error)
  } finally {
    reading.value = false
  }
}

async function change(action: string, run: () => Promise<string>) {
  if (busy.value) return
  pending.value = action
  writeError.value = ''
  status.value = ''
  try {
    const result = await run()
    if (result) {
      status.value = result
      await read()
    }
  } catch (error) {
    writeError.value = refusalText(error)
  } finally {
    pending.value = ''
  }
}

function saveGroup() {
  if (!canSave.value) return
  const group = { name: name.value.trim(), repos: [primary, ...extra.value] }
  void change('save', async () => {
    await act('POST', endpoint, group)
    shared.value = [...shared.value, group]
    if (name.value.trim() === group.name) name.value = ''
    return 'Saved group ' + group.name + '.'
  })
}

// This field lives inside New ticket. Its Enter must never submit the ticket.
function enter(event: KeyboardEvent) {
  if (event.isComposing) return
  event.preventDefault()
  saveGroup()
}

function forget(group: Group) {
  void change('forget:' + group.name, async () => {
    if (shared.value.includes(group)) {
      const accepted = await confirm('Forget ' + group.name + ' for this workspace?', {
        title: 'Remove group',
        verb: 'Forget',
      })
      if (!accepted) return ''
      await act('DELETE', endpoint + '?name=' + encodeURIComponent(group.name))
      shared.value = shared.value.filter((g) => g.name !== group.name)
    } else {
      local.value = local.value.filter((g) => !isGroup(g) || g.name !== group.name)
      save(key, local.value)
    }
    return 'Group removed.'
  })
}
</script>

<template>
  <Collapsible class="grid min-w-0 gap-2 text-sm" @update:open="$event && !busy && read()">
    <DisclosureButton variant="outline">Saved repository groups</DisclosureButton>
    <output
      v-if="status"
      aria-label="Saved group status"
      class="wrap-anywhere text-muted-foreground"
      >{{ status }}</output
    >
    <FieldError v-if="writeError" class="wrap-anywhere">{{ writeError }}</FieldError>
    <CollapsibleContent class="grid min-w-0 gap-3">
      <output v-if="reading" aria-label="Saved group request" class="text-muted-foreground"
        >Loading saved groups…</output
      >
      <div v-if="readError" class="flex flex-wrap items-center gap-2">
        <FieldError class="wrap-anywhere">{{ readError }}</FieldError>
        <Button type="button" variant="secondary" size="sm" :disabled="busy" @click="void read()"
          >Read again</Button
        >
      </div>
      <div
        v-for="group in available"
        :key="group.name"
        class="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-2"
      >
        <Button
          type="button"
          size="sm"
          class="h-auto min-h-8 min-w-0 justify-start py-1 whitespace-normal text-left wrap-anywhere"
          :title="group.repos.join(', ')"
          variant="secondary"
          :disabled="busy"
          @click="extra = group.repos.filter((repo) => repo !== primary)"
          >{{ group.name }} {{ shared.includes(group) ? '· Workspace' : '· This browser' }}</Button
        >
        <Button
          type="button"
          size="sm"
          variant="ghost"
          :disabled="busy"
          :aria-label="'Forget group ' + group.name"
          @click="forget(group)"
        >
          <Spinner
            v-if="pending === 'forget:' + group.name"
            data-icon="inline-start"
            aria-hidden="true"
          />Forget group
        </Button>
      </div>
      <Field v-if="extra.length" :data-invalid="duplicate || undefined">
        <FieldLabel :for="uid">Group name</FieldLabel>
        <div class="flex flex-wrap items-center gap-2">
          <Input
            :id="uid"
            :model-value="name"
            class="min-w-0 flex-1 basis-36"
            maxlength="80"
            aria-label="Group name"
            :aria-invalid="duplicate"
            :aria-describedby="duplicate ? `${uid}-problem` : `${uid}-hint`"
            placeholder="Web and API"
            @update:model-value="name = String($event)"
            @keydown.enter.stop="enter($event)"
          />
          <Button type="button" variant="outline" :disabled="!canSave" @click="saveGroup()">
            <Spinner v-if="pending === 'save'" data-icon="inline-start" aria-hidden="true" />Save
            group
          </Button>
        </div>
        <FieldError v-if="duplicate" :id="`${uid}-problem`"
          >Choose a different group name.</FieldError
        >
        <FieldDescription v-else :id="`${uid}-hint`"
          >Only repository names are shared with the workspace.</FieldDescription
        >
      </Field>
      <p v-else-if="!reading" class="text-muted-foreground">
        Choose at least two repositories to save a group.
      </p>
    </CollapsibleContent>
  </Collapsible>
</template>
