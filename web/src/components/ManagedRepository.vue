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
import { FolderGitIcon, CloudDownloadIcon } from '@hugeicons/core-free-icons'
const emit = defineEmits<{ created: [name: string] }>()
const search = ref('')
const client = useQueryClient()
const provider = ref('')
const origin = ref('')
const message = ref('')
const problem = ref('')
const busy = ref(false)
const providers = useQuery({
  queryKey: ['git-providers'],
  queryFn: ({ signal }) => ask<Provider[]>(gitProviders, signal),
})
const choices = useQuery({
  queryKey: ['provider-repositories', provider],
  enabled: () => !!provider.value,
  queryFn: ({ signal, queryKey }) =>
    ask<string[]>(gitProviders + '/' + String(queryKey[1]) + '/repositories', signal),
  retry: false,
})
const filtered = computed(() =>
  (choices.data.value ?? []).filter((url) =>
    decodeURIComponent(url).toLowerCase().includes(search.value.trim().toLowerCase()),
  ),
)
const canClone = computed(() => !busy.value && !!choices.data.value?.includes(origin.value))
watch(choices.data, (available) => {
  if (available && origin.value && !available.includes(origin.value)) {
    origin.value = ''
    problem.value = 'The selected repository is no longer available. Choose another repository.'
  }
})
watch(provider, () => {
  search.value = ''
  origin.value = ''
  problem.value = ''
  message.value = ''
})
async function add() {
  if (!canClone.value) return
  busy.value = true
  problem.value = ''
  message.value = ''
  try {
    const repository = await post<{ name: string }>('/api/projects', {
      provider: provider.value,
      origin: origin.value,
    })
    message.value = repository.name + ' is ready. Review its settings below.'
    origin.value = ''
    emit('created', repository.name)
    await Promise.all(
      [keys.repositories, keys.board, ['project-health']].map((queryKey) =>
        client.invalidateQueries({ queryKey }),
      ),
    )
  } catch (e) {
    problem.value = e instanceof Error ? e.message : 'Could not add repository.'
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <section class="grid min-w-0 gap-4 rounded-lg border bg-card p-5">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h2 class="inline-flex items-center gap-2 font-semibold">
        <HugeiconsIcon
          :icon="FolderGitIcon"
          class="size-5 text-muted-foreground"
          aria-hidden="true"
        />Add repository
      </h2>
      <RouterLink to="/git-providers" class="text-sm underline underline-offset-4"
        >Manage Git providers</RouterLink
      >
    </div>
    <p v-if="providers.isError.value" role="alert">Unable to load providers.</p>
    <p v-else-if="providers.isPending.value" class="text-sm">Loading providers…</p>
    <p v-else-if="providers.data.value?.length === 0" class="text-sm text-muted-foreground">
      Set up a Git provider first to choose a repository.
    </p>
    <form
      v-else
      class="grid min-w-0 items-end gap-3 md:grid-cols-[1fr_2fr_auto]"
      @submit.prevent="add()"
    >
      <Input
        v-if="(choices.data.value?.length ?? 0) > 12"
        :model-value="search"
        aria-label="Filter repositories"
        type="search"
        placeholder="Filter repositories"
        class="md:col-span-3"
        @update:model-value="search = String($event)"
        @input="origin = ''"
      />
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
      <Field class="min-w-0 gap-1.5"
        ><FieldLabel id="managed-origin-label" for="managed-origin">Repository</FieldLabel>
        <Select
          id="managed-origin"
          aria-labelledby="managed-origin-label"
          :model-value="origin"
          class="w-full min-w-0"
          :disabled="busy || !choices.data.value?.length"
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
      <Button :disabled="!canClone" type="submit"
        ><HugeiconsIcon :icon="CloudDownloadIcon" data-icon="inline-start" aria-hidden="true" />{{
          busy ? 'Cloning…' : 'Clone and add'
        }}</Button
      >
    </form>
    <div v-if="provider && choices.isError.value" class="flex items-center gap-3 text-sm">
      Cannot list repositories.
      <Button type="button" variant="outline" size="sm" @click="choices.refetch()">Retry</Button>
    </div>
    <FieldError v-else-if="provider && choices.data.value?.length === 0" key="field-error-1"
      >This account has no visible repositories. Check its permissions or choose another
      provider.</FieldError
    >
    <FieldError v-else-if="search && !filtered.length" key="field-error-2"
      >Try a different repository name.</FieldError
    >
    <p v-if="origin" class="break-all text-sm text-muted-foreground">
      Factory will manage a local clone of <span class="text-foreground">{{ origin }}</span
      >.
    </p>
    <FieldError v-if="problem" key="field-error-3">{{ problem }}</FieldError>
    <p v-if="message" aria-live="polite" class="text-sm">{{ message }}</p>
  </section>
</template>
