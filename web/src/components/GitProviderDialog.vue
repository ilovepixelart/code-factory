<script setup lang="ts">
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Tick02Icon } from '@hugeicons/core-free-icons'
import { Button } from '@/components/ui/button'
import EditorDialog from './EditorDialog.vue'
import { Field, FieldLabel, FieldError } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import SecretInput from '@/components/ui/input/SecretInput.vue'
import { Spinner } from '@/components/ui/spinner'
import { post, Refused } from '@/lib/actions'
import {
  hosts,
  linkedCount,
  providerIcons,
  gitProviders,
  type Provider,
  type Host,
} from '@/lib/gitProviders'
import { useOverlay } from '@/lib/overlayHistory'

const emit = defineEmits<{ saved: [provider: Provider]; opened: []; conflict: [] }>()
const open = useOverlay()
const editing = ref<Provider>()
const host = ref<Host>('github')
const namespace = ref('')
const account = useTemplateRef<InstanceType<typeof Input>>('account')
const token = useTemplateRef<InstanceType<typeof SecretInput>>('token')
const error = ref('')
const busy = ref(false)
let opener: HTMLElement | null = null

const label = computed(
  () =>
    ({
      github: 'Organization or username',
      gitlab: 'Group or subgroup path',
      azure: 'Organization',
    })[host.value],
)
// A rejected token is wiped. Retrying must never silently change access.
const retryWithToken = ref(false)
const tokenEntered = ref(false)
const locked = computed(() => editing.value && editing.value.repository_count !== 0)
const sameService = computed(() => editing.value?.host === host.value)
const unchanged = computed(
  () => sameService.value && editing.value?.namespace === namespace.value.trim(),
)
const keepToken = computed(() => !!editing.value?.token_set && sameService.value)
const newServiceToken = computed(() => !!editing.value?.token_set && !sameService.value)
const canLeaveBlank = computed(
  () => !locked.value && !newServiceToken.value && (keepToken.value || host.value !== 'azure'),
)
const required = computed(() => !canLeaveBlank.value || retryWithToken.value)

const description = computed(() => {
  const current = editing.value
  if (!current) return 'Connect an account to browse and clone its repositories.'
  if (!locked.value) return 'No linked repositories. You can change the service, account or token.'
  return `${linkedCount(current.repository_count)}. To use a different account, choose Add provider.`
})

function trackInput(event: Event) {
  tokenEntered.value = !!(event.target as HTMLInputElement).value
}

function clearAccess() {
  token.value?.take()
  tokenEntered.value = false
  retryWithToken.value = false
  error.value = ''
}

function show(event: MouseEvent, item?: Provider) {
  opener = event.currentTarget as HTMLElement
  emit('opened')
  clearAccess()
  editing.value = item
  host.value = item?.host ?? 'github'
  namespace.value = item?.namespace ?? ''
  open.value = true
}

function focusField() {
  if (locked.value) token.value?.focus()
  else (account.value?.$el as HTMLInputElement | undefined)?.focus()
}

function choose(key: Host) {
  if (host.value === key) return
  clearAccess()
  host.value = key
  namespace.value = key === editing.value?.host ? editing.value.namespace : ''
}

// Back, Escape, the backdrop and Cancel must all discard a pasted secret.
watch(
  open,
  (shown) => {
    if (!shown) clearAccess()
  },
  { flush: 'sync' },
)

function failureMessage(reason: unknown, secret: string) {
  // Never echo a submitted token, even if a proxy reflects it in the error detail.
  if (reason instanceof Refused && !(secret && reason.message.includes(secret))) {
    return reason.message
  }
  return 'Unable to save provider. Check the account and access token.'
}

function handleRefusal(reason: unknown, value: string) {
  if (reason instanceof Refused && reason.status === 409 && editing.value) emit('conflict')
  retryWithToken.value = open.value && !!value
  error.value = failureMessage(reason, value)
}

async function save() {
  if (busy.value || !token.value || !namespace.value.trim()) return
  const value = token.value.take()
  tokenEntered.value = false
  if (unchanged.value && !value) return
  if (required.value && !value) {
    error.value = 'Enter a personal access token.'
    token.value.focus()
    return
  }
  busy.value = true
  error.value = ''
  try {
    const result = await post<Provider>(gitProviders, {
      host: host.value,
      namespace: namespace.value.trim(),
      token: value.length ? value : null,
      replace_id: editing.value?.id,
      revision: editing.value?.revision,
    })
    emit('saved', result)
    open.value = false
  } catch (e) {
    handleRefusal(e, value)
  } finally {
    busy.value = false
  }
  if (open.value) {
    await nextTick()
    if (value) token.value?.focus()
    else focusField()
  }
}

defineExpose({ open: show, busy })
</script>
<template>
  <FieldError v-if="!open && error">{{ error }}</FieldError>
  <EditorDialog
    v-model:open="open"
    :title="editing ? 'Edit provider' : 'Add provider'"
    :description="description"
    :focus-field="focusField"
    :opener="opener"
    :busy="busy"
    :error="error"
    error-id="git-provider-error"
    @submit="save()"
  >
    <div v-if="editing && locked" class="flex items-center gap-3">
      <HugeiconsIcon :icon="providerIcons[host]" class="size-6 shrink-0" aria-hidden="true" />
      <div class="grid min-w-0 gap-0.5">
        <span class="font-medium wrap-anywhere">{{ editing.namespace }}</span>
        <span class="text-muted-foreground">{{ hosts[host] }}</span>
      </div>
    </div>
    <template v-else>
      <fieldset class="grid grid-cols-3 gap-2" :disabled="busy">
        <legend class="sr-only">Provider</legend>
        <Button
          v-for="(title, key) in hosts"
          :id="'git-host-' + key"
          :key="key"
          type="button"
          :variant="key === host ? 'ghost' : 'outline'"
          class="relative h-auto min-h-20 flex-col justify-start gap-2 whitespace-normal px-1 py-3 text-center"
          :class="
            key === host
              ? 'border-foreground/75 bg-primary/10 text-foreground ring-1 ring-foreground/40'
              : 'text-muted-foreground'
          "
          :aria-pressed="key === host"
          @click="choose(key)"
        >
          <HugeiconsIcon
            v-if="key === host"
            :icon="Tick02Icon"
            class="absolute top-1 right-1"
            aria-hidden="true"
            data-provider-selected
          />
          <HugeiconsIcon :icon="providerIcons[key]" aria-hidden="true" />{{ title }}
        </Button>
      </fieldset>
      <Field>
        <FieldLabel id="git-namespace-label" for="git-namespace">{{ label }}</FieldLabel>
        <Input
          id="git-namespace"
          ref="account"
          aria-labelledby="git-namespace-label"
          :model-value="namespace"
          :disabled="busy"
          required
          maxlength="255"
          autocomplete="off"
          :placeholder="host === 'gitlab' ? 'acme/platform' : 'acme'"
          @update:model-value="namespace = String($event)"
        />
      </Field>
    </template>
    <Field>
      <FieldLabel for="git-pat">
        Personal access token {{ required ? '' : '(optional)' }}
      </FieldLabel>
      <SecretInput
        id="git-pat"
        ref="token"
        :required="required"
        :disabled="busy"
        maxlength="4096"
        :aria-describedby="error ? 'git-token-help git-provider-error' : 'git-token-help'"
        @input="trackInput($event)"
      />
      <p id="git-token-help" class="text-sm text-muted-foreground">
        <template v-if="newServiceToken"
          >Enter a new token for {{ hosts[host] }}. This replaces your saved token after
          verification. Factory never sends the old token to another service.</template
        >
        <template v-else-if="locked"
          >Use a token that can read every linked repository. Your current access stays in place
          until verification succeeds.</template
        >
        <template v-else-if="retryWithToken && canLeaveBlank && !unchanged"
          >Enter the token again to retry, or choose how to continue below.</template
        >
        <template v-else-if="retryWithToken && unchanged"
          >Enter a new token to retry, or change the account.</template
        >
        <template v-else-if="keepToken"
          >Leave blank to keep the saved token when you change the account. Enter a new token to
          replace it.</template
        >
        <template v-else-if="editing && !required"
          >Leave blank to keep public access. For private repositories, enter a token with read
          access.</template
        >
        <template v-else>
          <template v-if="!required">Leave blank for public repositories. </template>
          Use a token with repository read access. Factory saves it on the host in macOS Keychain or
          the Linux keyring (including WSL).
        </template>
      </p>
    </Field>

    <Button
      v-if="retryWithToken && canLeaveBlank && !unchanged"
      :disabled="busy"
      variant="link"
      type="button"
      class="h-auto self-start p-0"
      @click="clearAccess()"
    >
      {{ keepToken ? 'Keep saved token instead' : 'Use public access instead' }}
    </Button>
    <template #submit>
      <Button
        type="submit"
        :disabled="busy || !namespace.trim() || ((required || unchanged) && !tokenEntered)"
      >
        <Spinner v-if="busy" data-icon="inline-start" />{{
          busy ? 'Checking access…' : 'Verify and save'
        }}
      </Button>
    </template>
  </EditorDialog>
</template>
