<script setup lang="ts">
import { Select, SelectItem } from '@/components/ui/select'
import { ref, watch, computed } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel, FieldError } from '@/components/ui/field'
import { ask, post } from '@/lib/actions'
import { gitProviders, hosts, type Provider } from '@/lib/gitProviders'
import { keys } from '@/lib/queryKeys'
import { HugeiconsIcon } from '@hugeicons/vue'
import { PlusSignIcon, CloudDownloadIcon } from '@hugeicons/core-free-icons'
import EditorDialog from './EditorDialog.vue'
import { settled, useOverlay } from '@/lib/overlayHistory'
import { announce, failed } from '@/lib/notice'

const emit = defineEmits<{ created: [name: string] }>()
const open = useOverlay()
const search = ref('')
const client = useQueryClient()
const provider = ref('')
const origin = ref('')
const problem = ref('')
const busy = ref(false)
const providers = useQuery({
  queryKey: ['git-providers'],
  enabled: open,
  queryFn: ({ signal }) => ask<Provider[]>(gitProviders, signal),
})
const choices = useQuery({
  queryKey: ['provider-repositories', provider],
  enabled: () => open.value && !!provider.value,
  queryFn: ({ signal, queryKey }) =>
    ask<string[]>(gitProviders + '/' + String(queryKey[1]) + '/repositories', signal),
  retry: false,
})
const filtered = computed(() =>
  (choices.data.value ?? []).filter((url) =>
    decodeURIComponent(url).toLowerCase().includes(search.value.trim().toLowerCase()),
  ),
)
const canClone = computed(
  () =>
    open.value &&
    !busy.value &&
    !providers.isError.value &&
    !!providers.data.value?.some((item) => item.id === provider.value) &&
    !choices.isFetching.value &&
    !choices.isError.value &&
    !!choices.data.value?.includes(origin.value),
)
watch(open, (shown) => {
  if (shown) {
    provider.value = ''
    problem.value = ''
  }
})
watch(choices.data, (available) => {
  if (available && origin.value && !available.includes(origin.value)) {
    origin.value = ''
    problem.value = 'The selected repository is no longer available. Choose another repository.'
  }
})
watch(origin, (next) => {
  if (next) problem.value = ''
})
watch(provider, () => {
  search.value = ''
  origin.value = ''
  problem.value = ''
})
async function manage(event: MouseEvent, navigate: () => Promise<unknown>) {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return
  event.preventDefault()
  // Pop the dialog's entry before routing so Back returns directly to the list.
  open.value = false
  await settled()
  await navigate()
}
async function add() {
  if (!canClone.value) return
  busy.value = true
  problem.value = ''
  try {
    const repository = await post<{ name: string }>('/api/projects', {
      provider: provider.value,
      origin: origin.value,
    })
    open.value = false
    announce({ notice: repository.name + ' added. Review its repository settings.', undo: null })
    emit('created', repository.name)
    void client.invalidateQueries({ queryKey: keys.repositories })
    void client.invalidateQueries({ queryKey: keys.board })
  } catch (e) {
    problem.value = e instanceof Error ? e.message : 'Could not add repository.'
    if (!open.value) failed(problem.value)
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <EditorDialog
    v-model:open="open"
    title="Add repository"
    description="Choose a Git provider and a repository. Factory manages the local clone."
    :busy="busy"
    :error="problem"
    @submit="add()"
  >
    <template #trigger>
      <Button type="button" :disabled="busy">
        <HugeiconsIcon :icon="PlusSignIcon" data-icon="inline-start" aria-hidden="true" />Add
        repository
      </Button>
    </template>
    <div v-if="providers.isError.value" class="flex flex-wrap items-center gap-3">
      <FieldError>Unable to load providers.</FieldError>
      <Button
        type="button"
        variant="outline"
        size="sm"
        :disabled="providers.isFetching.value"
        @click="providers.refetch()"
        >Try again</Button
      >
    </div>
    <output v-else-if="providers.isPending.value" aria-label="Providers">Loading providers…</output>
    <p v-else-if="providers.data.value?.length === 0" class="text-muted-foreground">
      Set up a Git provider first to choose a repository.
    </p>
    <template v-else>
      <Field class="min-w-0 gap-1.5"
        ><FieldLabel id="managed-provider-label" for="managed-provider">Git provider</FieldLabel>
        <Select
          id="managed-provider"
          aria-labelledby="managed-provider-label"
          :model-value="provider"
          class="w-full min-w-0"
          :disabled="busy"
          required
          @update:model-value="provider = String($event)"
        >
          <SelectItem value="" disabled>Choose provider</SelectItem>
          <SelectItem v-for="item in providers.data.value" :key="item.id" :value="item.id">
            {{ hosts[item.host] }} · {{ item.namespace }}
          </SelectItem>
        </Select>
      </Field>
      <Input
        v-if="(choices.data.value?.length ?? 0) > 12"
        :model-value="search"
        aria-label="Filter repositories"
        type="search"
        placeholder="Filter repositories"
        :disabled="busy"
        @update:model-value="search = String($event)"
        @input="origin = ''"
      />
      <Field class="min-w-0 gap-1.5"
        ><FieldLabel id="managed-origin-label" for="managed-origin">Repository</FieldLabel>
        <Select
          id="managed-origin"
          aria-labelledby="managed-origin-label"
          :model-value="origin"
          class="w-full min-w-0"
          :disabled="busy || choices.isFetching.value || choices.isError.value || !filtered.length"
          required
          @update:model-value="origin = String($event)"
        >
          <SelectItem value="" disabled>
            {{ choices.isFetching.value ? 'Loading repositories…' : 'Choose repository' }}
          </SelectItem>
          <SelectItem v-for="url in filtered" :key="url" :value="url">
            {{ decodeURIComponent(url.replace(/^https:\/\/[^/]+\//, '')) }}
          </SelectItem>
        </Select>
      </Field>
      <div
        v-if="provider && choices.isError.value"
        role="alert"
        class="flex items-center gap-3 text-sm"
      >
        Cannot list repositories.
        <Button
          type="button"
          variant="outline"
          size="sm"
          :disabled="choices.isFetching.value"
          @click="choices.refetch()"
          >Try again</Button
        >
      </div>
      <FieldError v-else-if="provider && choices.data.value?.length === 0" key="field-error-1"
        >This account has no visible repositories. Check its permissions or choose another
        provider.</FieldError
      >
      <FieldError v-else-if="search && !filtered.length" key="field-error-2"
        >Try a different repository name.</FieldError
      >
      <p v-if="origin" class="wrap-anywhere text-muted-foreground">
        <span class="font-medium text-foreground">Clone URL</span> · {{ origin }}
      </p>
    </template>
    <RouterLink v-if="!busy" v-slot="{ href, navigate }" custom to="/git-providers">
      <a :href="href" class="w-fit underline underline-offset-4" @click="manage($event, navigate)">
        {{ providers.data.value?.length ? 'Manage Git providers' : 'Set up a Git provider' }}
      </a>
    </RouterLink>
    <template #submit>
      <Button v-if="providers.data.value?.length" :disabled="!canClone" type="submit"
        ><HugeiconsIcon :icon="CloudDownloadIcon" data-icon="inline-start" aria-hidden="true" />{{
          busy ? 'Cloning…' : 'Clone and add'
        }}</Button
      >
    </template>
  </EditorDialog>
</template>
