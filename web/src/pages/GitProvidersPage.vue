<script setup lang="ts">
import { ref, computed, useTemplateRef } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel, FieldError } from '@/components/ui/field'
import SectionCard from '@/components/SectionCard.vue'
import SecretInput from '@/components/ui/input/SecretInput.vue'
import { Empty, EmptyDescription } from '@/components/ui/empty'
import { Input } from '@/components/ui/input'
import { ask, post } from '@/lib/actions'
import { hosts, gitProviders, type Provider, type Host } from '@/lib/gitProviders'

import { HugeiconsIcon } from '@hugeicons/vue'
import {
  Tick02Icon,
  GithubIcon,
  GitlabIcon,
  MicrosoftIcon,
  LockKeyIcon,
  ArrowRight01Icon,
} from '@hugeicons/core-free-icons'
const icons = { github: GithubIcon, gitlab: GitlabIcon, azure: MicrosoftIcon }
const saved = ref('')
const list = useQuery({
  queryKey: ['git-providers'],
  queryFn: ({ signal }) => ask<Provider[]>(gitProviders, signal),
})
const host = ref<Host>('github')
const namespace = ref('')
const token = useTemplateRef<InstanceType<typeof SecretInput>>('token')
const error = ref('')
const busy = ref(false)
const label = computed(
  () =>
    ({
      github: 'Organization or username',
      gitlab: 'Group or subgroup path',
      azure: 'Organization',
    })[host.value],
)

const replacing = ref<string>()
function replace(item: Provider) {
  reset()
  saved.value = ''
  host.value = item.host
  namespace.value = item.namespace
  replacing.value = item.id
  token.value?.focus()
}
function choose(key: Host) {
  if (host.value === key) return
  host.value = key
  reset()
}
function reset() {
  replacing.value = undefined
  token.value?.take()
  namespace.value = ''
  error.value = ''
}
async function save() {
  if (busy.value || !token.value) return
  saved.value = ''
  busy.value = true
  error.value = ''
  try {
    const value = token.value.take()
    const request = post<Provider>(gitProviders, {
      host: host.value,
      namespace: namespace.value.trim(),
      token: value.length ? value : null,
      replace_id: replacing.value,
    })
    const created = await request
    saved.value = created.namespace
    reset()
    await list.refetch()
  } catch (e) {
    error.value = e instanceof Error ? e.message : 'Unable to save provider.'
  } finally {
    busy.value = false
  }
}
</script>
<template>
  <div class="page-wide grid min-w-0 grid-cols-1 gap-6">
    <header class="flex flex-wrap items-center justify-between gap-3">
      <p class="text-sm text-muted-foreground">
        Connect an account to browse and clone its repositories.
      </p>
      <RouterLink
        class="inline-flex items-center gap-1 text-sm font-medium hover:underline"
        to="/repositories"
        >Go to Repositories
        <HugeiconsIcon :icon="ArrowRight01Icon" class="size-4" aria-hidden="true"
      /></RouterLink>
    </header>
    <div class="grid items-start gap-6 lg:grid-cols-2">
      <form class="grid gap-4 rounded-lg border p-5" @submit.prevent="save()">
        <h2 class="font-semibold">{{ replacing ? 'Update token' : 'Add Git provider' }}</h2>
        <fieldset class="grid grid-cols-3 gap-2" :disabled="busy || !!replacing">
          <legend class="sr-only">Provider</legend>
          <Button
            v-for="(title, key) in hosts"
            :id="'git-host-' + key"
            :key="key"
            type="button"
            :variant="key === host ? 'ghost' : 'outline'"
            class="relative h-auto min-h-24 flex-col whitespace-normal px-2 text-center"
            :class="
              key === host
                ? 'border-foreground/75 bg-primary/10 text-foreground'
                : 'text-muted-foreground'
            "
            :aria-pressed="key === host"
            @click="choose(key)"
          >
            <HugeiconsIcon
              v-if="key === host"
              :icon="Tick02Icon"
              class="absolute right-1 top-1"
              aria-hidden="true"
              data-provider-selected
            />
            <HugeiconsIcon :icon="icons[key]" aria-hidden="true" />{{ title }}
          </Button>
        </fieldset>
        <Field
          ><FieldLabel id="git-namespace-label" for="git-namespace">{{ label }}</FieldLabel>
          <Input
            id="git-namespace"
            aria-labelledby="git-namespace-label"
            :model-value="namespace"
            :readonly="!!replacing"
            :disabled="busy"
            required
            autocomplete="off"
            :placeholder="host === 'gitlab' ? 'acme/platform' : 'acme'"
            @update:model-value="namespace = String($event)"
        /></Field>
        <Field
          ><FieldLabel for="git-pat"
            >Personal access token
            {{
              host === 'azure' || replacing ? '' : '(optional for public repositories)'
            }}</FieldLabel
          >
          <SecretInput
            id="git-pat"
            ref="token"
            :required="host === 'azure' || !!replacing"
            :disabled="busy"
            maxlength="4096"
            aria-describedby="git-token-help"
          />
          <p id="git-token-help" class="text-sm text-muted-foreground">
            Use an existing token with repository read access. It is stored in this machine’s
            credential store.
          </p>
        </Field>
        <FieldError v-if="error">{{ error }}</FieldError>
        <Button type="submit" :disabled="busy || !namespace.trim()">{{
          busy ? 'Checking access…' : 'Verify and save'
        }}</Button>
        <Button v-if="replacing" variant="ghost" type="button" :disabled="busy" @click="reset()"
          >Cancel</Button
        >
      </form>
      <SectionCard
        title="Configured providers"
        heading="configured-git-providers"
        :count="list.data.value?.length ?? 0"
        :empty="list.data.value?.length === 0"
      >
        <template #empty
          ><Empty
            ><EmptyDescription
              >Save your first provider to browse its repositories.</EmptyDescription
            ></Empty
          ></template
        >
        <p v-if="list.isError.value" role="alert">Could not load providers.</p>
        <p v-else-if="list.isPending.value">Loading providers…</p>
        <div
          v-for="item in list.data.value"
          :key="item.id"
          class="flex items-center gap-3 border-t pt-4 text-sm"
        >
          <div class="grid size-10 shrink-0 place-items-center rounded-lg bg-muted">
            <HugeiconsIcon :icon="icons[item.host]" class="size-5" aria-hidden="true" />
          </div>
          <div class="grid min-w-0 gap-1">
            <strong class="break-all">{{ item.namespace }}</strong>
            <span class="text-muted-foreground"
              >{{ hosts[item.host] }} ·
              {{ item.token_set ? 'Personal access token' : 'Public access' }}</span
            >
          </div>
          <Button
            type="button"
            variant="outline"
            size="sm"
            class="ml-auto"
            :disabled="busy"
            @click="replace(item)"
          >
            <HugeiconsIcon :icon="LockKeyIcon" data-icon="inline-start" aria-hidden="true" />
            {{ item.token_set ? 'Update token' : 'Add token' }}
          </Button>
        </div>
        <p v-if="saved" aria-live="polite" class="rounded-md bg-muted p-3 text-sm">
          {{ saved }} saved.
          <RouterLink to="/repositories" class="font-medium underline underline-offset-4"
            >Choose a repository</RouterLink
          >
        </p>
      </SectionCard>
    </div>
  </div>
</template>
