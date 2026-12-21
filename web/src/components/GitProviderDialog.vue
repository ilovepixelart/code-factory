<script setup lang="ts">
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Tick02Icon } from '@hugeicons/core-free-icons'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Field, FieldLabel, FieldError, FieldGroup } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import SecretInput from '@/components/ui/input/SecretInput.vue'
import { Spinner } from '@/components/ui/spinner'
import { post, Refused } from '@/lib/actions'
import { hosts, providerIcons, gitProviders, type Provider, type Host } from '@/lib/gitProviders'
import { useOverlay } from '@/lib/overlayHistory'

const emit = defineEmits<{ saved: [provider: Provider]; opened: [] }>()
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
// A rejected token is wiped. Retrying must never silently change access to public.
const retryWithToken = ref(false)
const publicAllowed = computed(() => host.value !== 'azure' && !editing.value)
const required = computed(() => !publicAllowed.value || retryWithToken.value)

function clearAccess() {
  token.value?.take()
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
  if (editing.value) token.value?.focus()
  else (account.value?.$el as HTMLInputElement | undefined)?.focus()
}

function choose(key: Host) {
  if (host.value === key) return
  clearAccess()
  host.value = key
  namespace.value = ''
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

async function save() {
  if (busy.value || !token.value || !namespace.value.trim()) return
  const value = token.value.take()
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
    })
    emit('saved', result)
    open.value = false
  } catch (e) {
    retryWithToken.value = open.value && publicAllowed.value && !!value
    error.value = failureMessage(e, value)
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
  <Dialog v-model:open="open">
    <DialogContent
      as="form"
      class="max-h-[calc(100dvh-2rem)] grid-rows-[auto_minmax(0,1fr)_auto] gap-0 overflow-hidden p-0 sm:max-w-xl"
      :show-close-button="!busy"
      :aria-busy="busy"
      @submit.prevent="save()"
      @open-auto-focus.prevent="focusField()"
      @close-auto-focus.prevent="opener?.focus()"
      @escape-key-down="busy && $event.preventDefault()"
      @interact-outside="busy && $event.preventDefault()"
    >
      <DialogHeader class="border-b p-4 pr-12 sm:px-6 sm:pr-12">
        <DialogTitle>{{ editing ? 'Edit provider' : 'Add provider' }}</DialogTitle>
        <DialogDescription>
          {{
            editing
              ? 'Update access for this account. Connected repositories stay linked.'
              : 'Connect an account to browse and clone its repositories.'
          }}
        </DialogDescription>
      </DialogHeader>
      <FieldGroup class="min-h-0 gap-4 overflow-y-auto overscroll-contain p-4 sm:px-6">
        <div v-if="editing" class="flex items-center gap-3">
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
          />
          <p id="git-token-help" class="text-sm text-muted-foreground">
            <template v-if="!required">Leave blank for public repositories. </template>
            Use a token with repository read access. Factory saves it on the host in macOS Keychain
            or the Linux keyring (including WSL).
          </p>
        </Field>
        <FieldError v-if="error" id="git-provider-error" class="wrap-anywhere">{{
          error
        }}</FieldError>
        <Button
          v-if="retryWithToken"
          :disabled="busy"
          variant="link"
          type="button"
          class="h-auto self-start p-0"
          @click="clearAccess()"
        >
          Use public access instead
        </Button>
      </FieldGroup>
      <DialogFooter class="flex-row flex-wrap justify-end border-t p-4 sm:px-6">
        <Button type="button" variant="outline" :disabled="busy" @click="open = false"
          >Cancel</Button
        >
        <Button type="submit" :disabled="busy || !namespace.trim()">
          <Spinner v-if="busy" data-icon="inline-start" />{{
            busy ? 'Checking access…' : 'Verify and save'
          }}
        </Button>
      </DialogFooter>
    </DialogContent>
  </Dialog>
</template>
