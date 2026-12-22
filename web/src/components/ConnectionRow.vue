<script setup lang="ts">
import EditDialogButton from './EditDialogButton.vue'
import ContentCard from './ContentCard.vue'
import { Badge } from '@/components/ui/badge'
import { computed, ref } from 'vue'
import {
  connectionBodyOf,
  connectionDraftOf,
  kindLabel,
  type Checked,
  type ConnectionDraft,
  type Kind,
  type ListedConnection,
} from '../lib/connections'
import { confirm } from '../lib/confirm'
import { useAction } from '../lib/notice'
import ConnectionForm from './ConnectionForm.vue'
import ModelList from './ModelList.vue'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { FieldError } from '@/components/ui/field'
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemFooter,
  ItemTitle,
} from '@/components/ui/item'

// One defined connection: where it points, its key variable, whether it answers and its models;
// Edit opens a dialog, Remove takes the connection out. `status` is the last finished check's, null
// before one answers; `checking` while it is being checked.
const props = defineProps<{
  editBlock?: string | undefined
  connection: ListedConnection
  kinds: Kind[]
  status: Checked | null
  checking: boolean
}>()
const emit = defineEmits<{ changed: [] }>()

// A connection of the owner's codex login is not asked: its status is whether the login file serves.
const usesLogin = computed(
  () => props.kinds.find((k) => k.kind === props.connection.kind)?.key === 'login',
)
// A key variable holding no value is said on the key line; its check says nothing else, as the
// board asks nothing without the key.
const keyMissing = computed(() => Boolean(props.connection.key_env) && !props.connection.key_set)

const editing = ref(false)
const { busy, error, send: sendTo } = useAction()
const address = computed(() => `/api/connections/${encodeURIComponent(props.connection.name)}`)

async function send(method: 'PATCH' | 'DELETE', body?: object): Promise<void> {
  if (busy.value) return
  await sendTo(method, address.value, body, () => {
    emit('changed')
  })
  if (!error.value) editing.value = false
}

// Removing a connection asks first, as deleting a ticket does.
async function remove(): Promise<void> {
  if (
    await confirm(props.connection.name, {
      title: 'Remove connection',
      verb: 'Remove',
      undoable: true,
    })
  ) {
    await send('DELETE')
  }
}

function open(): void {
  error.value = ''
  editing.value = true
}

function save(draft: ConnectionDraft): void {
  void send('PATCH', connectionBodyOf(draft))
}
</script>

<template>
  <ContentCard role="listitem" :aria-label="connection.name">
    <Item class="py-3">
      <ConnectionForm
        v-if="editing"
        :name="`Edit ${connection.name}`"
        :start="connectionDraftOf(connection)"
        :kinds="kinds"
        submit="Save"
        :error="error"
        :busy="busy"
        @save="save($event)"
        @cancel="editing = false"
      />
      <ItemContent class="min-w-0 wrap-anywhere max-sm:basis-full">
        <ItemTitle class="line-clamp-none font-mono">{{ connection.name }}</ItemTitle>
        <ItemDescription class="line-clamp-none">
          <span class="flex flex-wrap items-center gap-x-2 gap-y-1">
            <Badge variant="outline">{{ kindLabel(kinds, connection.kind) }}</Badge>
            <span class="font-mono">{{ connection.base_url }}</span>
            <span v-if="connection.key_env">
              key: <span class="font-mono">{{ connection.key_env }}</span>
              <span v-if="connection.key_set"> set</span>
              <span v-else class="text-foreground"> not set</span>
            </span>
            <span v-else>no key</span>
          </span>
        </ItemDescription>
        <span v-if="checking" class="text-muted-foreground">checking</span>
        <span v-else-if="status?.answers">{{
          usesLogin ? "uses this machine's codex login" : 'answers'
        }}</span>
        <span v-else-if="status && !keyMissing" class="text-destructive">{{ status.problem }}</span>
        <ItemDescription
          v-if="!checking && !keyMissing && status?.problem === 'connection refused'"
          class="line-clamp-none"
        >
          Check that the server is running and listening on the configured host and port. Then
          select Check.
        </ItemDescription>
        <ModelList v-if="status" :models="status.models" />
      </ItemContent>
      <ItemActions class="flex-wrap">
        <EditDialogButton variant="secondary" :blocked="editBlock" :disabled="busy" @edit="open()">
          Edit <span class="sr-only">{{ connection.name }}</span>
        </EditDialogButton>
        <Button type="button" variant="secondary" :disabled="busy" @click="void remove()">
          <Spinner v-if="busy" data-icon="inline-start" />Remove
          <span class="sr-only">{{ connection.name }}</span>
        </Button>
      </ItemActions>
      <ItemFooter v-if="!editing && error"
        ><FieldError>{{ error }}</FieldError></ItemFooter
      >
    </Item>
  </ContentCard>
</template>
