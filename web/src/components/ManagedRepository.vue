<script setup lang="ts">
import { Select, SelectItem } from '@/components/ui/select'
import { ref, watch, computed, onMounted } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import RepositoryCatalog from './RepositoryCatalog.vue'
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
const selected = computed(() => providers.data.value?.find((item) => item.id === provider.value))
const available = computed(
  () => open.value && !providers.isFetching.value && !providers.isError.value && !!selected.value,
)
const choices = useQuery({
  queryKey: ['provider-repositories', provider],
  enabled: available,
  queryFn: ({ signal, queryKey }) =>
    ask<string[]>(
      gitProviders + '/' + encodeURIComponent(String(queryKey[1])) + '/repositories',
      signal,
    ),
  retry: false,
})
const canClone = computed(
  () =>
    available.value &&
    !busy.value &&
    !choices.isFetching.value &&
    !choices.isError.value &&
    !!choices.data.value?.includes(origin.value),
)
onMounted(() => {
  // Consume the shortcut before the overlay pushes its own history entry.
  const state = history.state as { addFromProvider?: unknown } | null
  if (typeof state?.addFromProvider !== 'string' || !state.addFromProvider) return
  history.replaceState({ ...state, addFromProvider: null }, '')
  provider.value = state.addFromProvider
  open.value = true
})
watch(open, (shown) => {
  if (shown) return
  provider.value = ''
  origin.value = ''
  problem.value = ''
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
    void client.invalidateQueries({ queryKey: ['git-providers'] })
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
      <RepositoryCatalog
        :key="provider"
        v-model="origin"
        :urls="available ? (choices.data.value ?? []) : []"
        :loading="providers.isFetching.value || choices.isFetching.value"
        :disabled="busy || choices.isError.value"
      />
      <FieldError
        v-if="provider && !providers.isFetching.value && !selected"
        key="missing-provider"
      >
        This provider is no longer available. Choose another provider.
      </FieldError>
      <div
        v-else-if="available && choices.isError.value"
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
      <FieldError v-else-if="available && choices.data.value?.length === 0" key="field-error-1"
        >This account has no visible repositories. Check its permissions or choose another
        provider.</FieldError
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
