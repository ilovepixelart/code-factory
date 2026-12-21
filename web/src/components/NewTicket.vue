<script setup lang="ts">
import { useTicketReceipt } from '@/lib/ticketReceipt'
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import TicketRepositories from './TicketRepositories.vue'
import EditorDialog from './EditorDialog.vue'
import { useRepositoryGroup } from '@/lib/repositoryGroup'
import RepositoryGroup from './RepositoryGroup.vue'
import RepositorySetupCheck from './RepositorySetupCheck.vue'
import { Field as VeeField, useForm } from 'vee-validate'
import { computed, reactive, useTemplateRef, watch } from 'vue'
import { latest } from '../lib/latest'
import { ticketHref } from '../lib/ticket'
import { failed, useAction } from '../lib/notice'
import { useOverlay } from '../lib/overlayHistory'
import { useTicketRepositories } from '../lib/ticketRepositories'
import { followTemplate, templateFor } from '../lib/templates'
import PropertyGroups from './ticket/PropertyGroups.vue'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { Field, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'

// The new ticket dialog (shadcn-vue's Dialog, a focused task that takes input): its title, its
// description, then where it goes and what it is (Repository, Type, Priority, Labels) with the rest
// folded under More properties. The description follows the type's template until the person writes
// in it. The title is the one
// field checked before sending (VeeValidate); the board refuses the rest.
// The fields' ids start with `prefix`, so a second sheet in the page (a ticket's child sheet)
// never repeats the board's.
const { prefix = 'new' } = defineProps<{ prefix?: string }>()
const { ticketLabel, refreshAfterCreate } = useTicketReceipt()
const open = useOverlay()
const title = useTemplateRef<InstanceType<typeof Input>>('title')
const focusField = (): void => (title.value?.$el as HTMLInputElement | undefined)?.focus()
const { busy, error, send } = useAction()
const { handleSubmit, resetForm, setFieldError, values } = useForm<{ title: string }>({
  validationSchema: {
    title: (value: unknown) =>
      (typeof value === 'string' && value.trim() !== '') || 'Give the ticket a title',
  },
  initialValues: { title: '' },
  // The dialog unmounts its content while closed; a dismissed draft keeps its title.
  keepValuesOnUnmount: true,
})
const blank = () => ({
  repository: '',
  description: '',
  type: 'feature',
  priority: '',
  due: '',
  labels: '',
  assignee: '',
  blocked: '',
  parent: '',
  blocked_by: '',
  budget: '',
  branch: '',
  tests: '',
  e2e: '',
  pages: '',
  caused_by: '',
  parallel: '',
  source: '',
})
const ticket = reactive(blank())
const { resetGroup, groupPayload, extra, targets, coordination } = useRepositoryGroup(ticket)
let lastTemplate = ''
// The preset the form was last opened for: a form dismissed and opened again for the same one
// keeps its text, any other starts blank.
let openedFor: string | null = null
const templates = latest()
const {
  repositories,
  reading,
  readFailed,
  problem,
  ready,
  begin,
  refresh,
  removeMissing,
  remember,
} = useTicketRepositories(ticket, extra, targets, open, busy)

async function loadTemplate(): Promise<void> {
  if (!ticket.repository) return
  const asked = { repository: ticket.repository, type: ticket.type }
  const current = templates.take()
  // A template the board does not answer leaves the description as it is.
  const template = await templateFor(asked.repository, asked.type).catch(() => null)
  if (template === null || !current()) return
  if (asked.repository !== ticket.repository || asked.type !== ticket.type) return
  ticket.description = followTemplate(ticket.description, lastTemplate, template)
  if (ticket.description === template) lastTemplate = template
}
watch(
  () => [ticket.repository, ticket.type],
  () => void loadTemplate(),
)

/** Open a blank form, or one for a child (CF-817): `parent` fills Parent, and `repository` is
 *  chosen when the board lists it, else the first listed. A form closed without Create or Cancel
 *  and opened again for the same preset keeps what was typed. */
async function show(preset: { repository?: string; parent?: string } = {}): Promise<void> {
  if (busy.value) return
  const key = `${preset.repository ?? ''}|${preset.parent ?? ''}`
  const kept = !open.value && openedFor === key
  openedFor = key
  if (!kept) discard(preset.parent)
  error.value = ''
  setFieldError('title', undefined)
  open.value = true
  await begin(preset.repository)
}

function discard(parent = ''): void {
  resetGroup()
  Object.assign(ticket, blank(), { parent })
  resetForm({ values: { title: '' } })
  lastTemplate = ''
}

/** Caused by is a bug's property: what was typed for one is not sent once the type is another. */
const sent = () => ({
  ...ticket,
  title: values.title,
  caused_by: ticket.type === 'bug' ? ticket.caused_by : '',
})

/** A refusal stays in the form with every typed value; the dialog closes once the board took it. */
const replaceable = computed(() => /^(CF-\d+) is (?:in Trash|archived)\./u.exec(error.value)?.[1])
const existing = computed(() => /^(CF-\d+) is active and already owns/u.exec(error.value)?.[1])
watch(
  () => [ticket.repository, ticket.source],
  () => {
    if (replaceable.value || existing.value) error.value = ''
  },
)

watch(error, (value) => {
  // Back can close an overlay while a request is still in flight.
  if (value && !open.value) failed(value)
})

const submit = (action?: 'replace' | 'restore') =>
  handleSubmit(async () => {
    const repository = ticket.repository
    if (!ready.value || busy.value || !open.value) return
    const body = action
      ? { ...sent(), source_action: action, source_ticket: replaceable.value }
      : sent()
    const count = targets.value.length
    const grouped = count > 1
    const payload = groupPayload(body)
    await send('POST', grouped ? '/api/ticket-groups' : '/api/tickets', payload, (answer) => {
      remember(repository)
      open.value = false
      discard()
      void refreshAfterCreate(answer.id, repository, count, action === 'restore')
    })
  }, focusField)

defineExpose({ open: show })
</script>

<template>
  <EditorDialog
    v-model:open="open"
    title="New ticket"
    size="medium"
    description="Describe the change and why it matters. The ticket starts in Spec."
    :busy="busy"
    :error="problem || error"
    :error-id="`${prefix}-error`"
    :focus-field="focusField"
    novalidate
    @submit="submit()($event)"
    @cancel="discard()"
  >
    <FieldGroup class="gap-4 min-w-0" :inert="busy">
      <VeeField v-slot="{ value, handleChange, errors }" name="title">
        <Field :data-invalid="errors.length ? true : undefined">
          <FieldLabel :for="`${prefix}-title`">Title</FieldLabel>
          <Input
            :id="`${prefix}-title`"
            ref="title"
            name="title"
            :model-value="value"
            aria-required="true"
            :aria-invalid="errors.length ? true : undefined"
            :aria-describedby="errors.length ? `${prefix}-title-error` : undefined"
            placeholder="Ticket title"
            @update:model-value="handleChange($event)"
          />
          <FieldError v-if="errors.length" :id="`${prefix}-title-error`" :errors="errors" />
        </Field>
      </VeeField>
      <Field>
        <FieldLabel :for="`${prefix}-description`">Description</FieldLabel>
        <Textarea
          :id="`${prefix}-description`"
          :model-value="ticket.description"
          name="description"
          class="min-h-36"
          placeholder="What and why. Markdown; lines starting with - [ ] count as a checklist."
          @update:model-value="ticket.description = String($event)"
        />
      </Field>
      <section aria-label="Properties">
        <PropertyGroups
          :model-value="ticket"
          :prefix="prefix"
          mode="create"
          :repositories="repositories"
          folded
        >
          <template v-if="!ticket.parent || !repositories.length" #projects>
            <Field v-if="!repositories.length && (reading || readFailed)">
              <span class="text-sm font-medium">Repositories</span>
              <output
                v-if="reading"
                aria-label="Repository list"
                class="flex items-center gap-2 text-sm text-muted-foreground"
                aria-busy="true"
                ><Spinner aria-hidden="true" />Loading repositories…</output
              >
              <span v-else class="text-sm text-muted-foreground">List unavailable</span>
            </Field>
            <TicketRepositories
              v-else
              :id="`${prefix}-repository`"
              v-model="ticket.repository"
              v-model:extra="extra"
              :repositories="repositories"
            />
          </template>
        </PropertyGroups>
      </section>
      <RepositoryGroup
        v-if="repositories.length > 1 && !ticket.parent"
        v-model="extra"
        v-model:coordination="coordination"
        :primary="ticket.repository"
        :repositories="repositories"
        @primary="ticket.repository = $event"
      />
      <Collapsible v-if="ready">
        <CollapsibleTrigger as-child
          ><Button type="button" variant="ghost"
            >Verify repository setup</Button
          ></CollapsibleTrigger
        >
        <CollapsibleContent>
          <RepositorySetupCheck
            v-for="target in targets"
            :key="target"
            :repository="target"
            class="mt-3"
          />
        </CollapsibleContent>
      </Collapsible>
    </FieldGroup>
    <template #secondary>
      <Button
        v-if="readFailed"
        key="retry"
        type="button"
        size="sm"
        variant="secondary"
        data-read-again
        @click="refresh()"
        >Read again</Button
      >
      <Button
        v-else-if="problem"
        key="remove"
        type="button"
        size="sm"
        variant="secondary"
        @click="removeMissing()"
        >Remove unavailable</Button
      >
      <Button v-else-if="existing" key="existing" as-child variant="link"
        ><a :href="ticketHref(ticket.repository, existing)"
          >Open {{ ticketLabel(ticket.repository, existing) }}</a
        ></Button
      >
      <p v-else-if="replaceable" class="basis-full text-sm text-muted-foreground">
        Restore keeps the original ticket and discards this draft. A fresh ticket takes over the
        issue link and leaves {{ ticketLabel(ticket.repository, replaceable) }} in its current
        state.
      </p>
    </template>
    <template #submit>
      <template v-if="replaceable && !problem">
        <Button
          type="button"
          variant="outline"
          :disabled="busy || !ready"
          @click="submit('restore')()"
          >Restore {{ ticketLabel(ticket.repository, replaceable) }}</Button
        >
        <Button type="button" :disabled="busy || !ready" @click="submit('replace')()"
          >Create fresh ticket</Button
        >
      </template>
      <Button v-else type="submit" :disabled="busy || !ready"
        ><Spinner v-if="busy" data-icon="inline-start" />{{
          targets.length > 1 ? `Create ${targets.length} tickets` : 'Create ticket'
        }}</Button
      >
    </template>
  </EditorDialog>
</template>
