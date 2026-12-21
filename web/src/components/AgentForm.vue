<script setup lang="ts">
import { Field as VeeField, useForm } from 'vee-validate'
import { computed, ref, useId, useTemplateRef } from 'vue'
import type { Changed } from '../generated/Changed'
import type { ContextVersion } from '../generated/ContextVersion'
import AgentContextHistory from './AgentContextHistory.vue'
import type { Stage } from '../lib/board'
import { announce } from '../lib/notice'
import { useMountedEditor } from '@/lib/overlayHistory'
import EditorDialog from './EditorDialog.vue'
import { useReturnFocus } from '../lib/returnFocus'
import { NAME_LIMIT, type AgentDraft, type Gap } from '../lib/roster'
import AgentContextField from './AgentContextField.vue'
import AgentLimitFields from './AgentLimitFields.vue'
import AgentScopeFields from './AgentScopeFields.vue'
import ModelSelector from './ai/ModelSelector/ModelSelector.vue'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { Field, FieldDescription, FieldError, FieldGroup, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Select, SelectItem } from '@/components/ui/select'

// The fields of an agent, for adding one or changing it. While a connection is chosen, the models
// it answered with are offered in the Model field's menu; the picked harness's gaps are listed below its
// row. Context, the owner's text for its runs, follows them (AgentContextField) and, for an agent
// that has them, its earlier versions, each restored by `restore` (CF-1163). The form's state and
// its checks are VeeValidate's, from field validation rules; the board refuses what they let through.
const props = withDefaults(
  defineProps<{
    name: string
    start: AgentDraft
    runtimes: string[]
    gaps: Record<string, Gap[]>
    roles: Stage[]
    connections: string[]
    models: Record<string, string[]>
    harnessModels?: Record<string, string[]> | undefined
    submit: string
    error: string
    busy: boolean
    history?: ContextVersion[]
    now?: number
    restore?: ((at: number) => Promise<Changed | undefined>) | undefined
    undoRestore?: ((token: string) => Promise<Changed | undefined>) | undefined
  }>(),
  {
    harnessModels: undefined,
    history: () => [],
    now: () => Date.now() / 1000,
    restore: undefined,
    undoRestore: undefined,
  },
)
const emit = defineEmits<{ save: [draft: AgentDraft]; cancel: [] }>()

const limit = (value: unknown) =>
  value === '' ||
  (typeof value === 'number' && Number.isInteger(value) && value >= 1) ||
  'A limit is a whole number from 1'
const { handleSubmit, setFieldValue, values } = useForm<AgentDraft>({
  validationSchema: {
    name: (value: unknown) =>
      (typeof value === 'string' && value.trim() !== '') || 'Give the agent a name',
    tokens: limit,
    minutes: limit,
  },
  initialValues: { ...props.start },
})
const nameField = useTemplateRef<InstanceType<typeof Input>>('nameField')
const receipt = ref<Changed>()
const open = useMountedEditor(() => {
  if (receipt.value?.undo && !props.busy) announce(receipt.value)
  emit('cancel')
})
function focusName() {
  const input = nameField.value?.$el as HTMLInputElement | undefined
  input?.focus()
}
useReturnFocus()
const contextRefused = computed(() => props.error.startsWith('context '))
const viewing = ref<number | null>(null)
const restoring = ref<number | null>(null)

const before = ref('')
const restored = ref('')
async function restoreVersion(version: ContextVersion): Promise<void> {
  if (!props.restore || props.busy || restoring.value !== null) return
  restoring.value = version.at
  const previous = values.context
  const answer = await props.restore(version.at)
  if (answer) {
    before.value = previous
    restored.value = version.context
    receipt.value = answer
    setFieldValue('context', version.context)
    viewing.value = null
  }
  restoring.value = null
}
async function undoVersion() {
  if (props.busy || !props.undoRestore || !receipt.value?.undo) return
  const token = receipt.value.undo
  receipt.value = undefined
  const answer = await props.undoRestore(token)
  if (!answer) return
  receipt.value = { notice: answer.notice, undo: null }
  if (values.context === restored.value) setFieldValue('context', before.value)
}
const needsConnection = computed(() => values.runtime === 'codex' && !values.connection)
const ready = computed(() => values.name.trim() !== '' && !needsConnection.value)
const offered = computed(() =>
  values.connection
    ? (props.models[values.connection] ?? [])
    : (props.harnessModels?.[values.runtime] ?? []),
)
const lacks = computed(() => props.gaps[values.runtime] ?? [])
// The harnesses a connection runs on are the ones the Harness field offers.
const harnesses = computed(() =>
  new Intl.ListFormat('en', { type: 'disjunction' }).format(props.runtimes),
)
const uid = useId()
const save = handleSubmit(() => {
  if (open.value && !props.busy && restoring.value === null && ready.value)
    emit('save', { ...values })
})
</script>

<template>
  <EditorDialog
    v-model:open="open"
    :title="name"
    size="wide"
    :error-id="`${uid}-error`"
    description="Choose a harness, model and the work this agent can take."
    :busy="busy || restoring !== null"
    :error="error"
    :focus-field="focusName"
    @submit="save($event)"
  >
    <fieldset :disabled="busy || restoring !== null" class="min-w-0">
      <FieldGroup class="gap-4">
        <VeeField v-slot="{ value, handleChange, errors }" name="name">
          <Field :data-invalid="errors.length ? true : undefined">
            <FieldLabel :for="`${uid}-name`">Name</FieldLabel>
            <Input
              :id="`${uid}-name`"
              ref="nameField"
              name="name"
              :model-value="value"
              class="font-mono"
              :maxlength="NAME_LIMIT"
              autocomplete="off"
              :aria-invalid="errors.length ? true : undefined"
              @update:model-value="handleChange($event)"
            />
            <FieldError v-if="errors.length" :errors="errors" />
          </Field>
        </VeeField>
        <FieldGroup class="grid grid-cols-1 items-start gap-4 @lg/field-group:grid-cols-2">
          <VeeField v-slot="{ value, handleChange }" name="runtime">
            <Field>
              <FieldLabel :for="`${uid}-runtime`">Harness</FieldLabel>
              <Select
                :id="`${uid}-runtime`"
                name="runtime"
                :model-value="value"
                class="w-full"
                :aria-describedby="lacks.length ? `${uid}-lacks` : undefined"
                @update:model-value="handleChange($event)"
              >
                <SelectItem v-for="runtime in runtimes" :key="runtime" :value="runtime">
                  {{ runtime }}
                </SelectItem>
              </Select>
            </Field>
          </VeeField>
          <VeeField v-slot="{ value, handleChange }" name="model">
            <Field>
              <FieldLabel :for="`${uid}-model`">Model</FieldLabel>
              <ModelSelector
                :id="`${uid}-model`"
                :model-value="String(value ?? '')"
                :connection="values.connection || values.runtime"
                :models="offered"
                :describedby="`${uid}-model-hint`"
                @update:model-value="handleChange($event)"
              />
              <FieldDescription :id="`${uid}-model-hint`"
                >Empty: the harness's default model.
                <span v-if="offered.length">Choose from Models or enter a custom ID.</span>
                <span v-else-if="values.runtime === 'codex' && !values.connection"
                  >Choose a Codex login connection to see its models.</span
                >
              </FieldDescription>
            </Field>
          </VeeField>
        </FieldGroup>
        <div v-if="lacks.length" :id="`${uid}-lacks`" class="text-sm text-muted-foreground">
          <p>This harness lacks:</p>
          <ul class="list-disc pl-4">
            <li v-for="gap in lacks" :key="gap.guarantee">{{ gap.guarantee }}: {{ gap.why }}</li>
          </ul>
        </div>
        <AgentScopeFields :roles="roles" />
        <VeeField v-slot="{ value, handleChange }" name="connection">
          <Field>
            <FieldLabel :for="`${uid}-connection`">Connection</FieldLabel>
            <Select
              :id="`${uid}-connection`"
              name="connection"
              :model-value="value"
              class="w-full"
              :aria-describedby="`${uid}-connection-hint`"
              @update:model-value="handleChange($event)"
            >
              <SelectItem value="" :disabled="values.runtime === 'codex'">{{
                values.runtime === 'codex' ? 'Choose a connection' : 'None'
              }}</SelectItem>
              <SelectItem v-for="connection in connections" :key="connection" :value="connection">
                {{ connection }}
              </SelectItem>
            </Select>
            <FieldDescription :id="`${uid}-connection-hint`"
              ><template v-if="values.runtime === 'codex'"
                >Codex requires a Codex login, OpenRouter or local server connection.</template
              ><template v-else
                >None: the harness's own login; a connection runs on the
                {{ harnesses }} harness</template
              ></FieldDescription
            >
          </Field>
        </VeeField>
        <AgentLimitFields />
        <VeeField v-slot="{ value, handleChange }" name="context">
          <AgentContextField
            :id="`${uid}-context`"
            :model-value="String(value ?? '')"
            :refused-by="contextRefused ? `${uid}-error` : ''"
            @update:model-value="handleChange($event)"
          />
        </VeeField>
        <AgentContextHistory
          v-if="history.length"
          v-model:viewing="viewing"
          :history="history"
          :now="now"
          :busy="busy"
          :restoring="restoring"
          @restore="restoreVersion($event)"
        />
      </FieldGroup>
    </fieldset>
    <template #secondary>
      <div
        v-if="receipt"
        class="flex min-w-0 basis-full items-center justify-between gap-2 text-sm"
      >
        <output aria-label="Context change" class="wrap-anywhere">{{ receipt.notice }}</output>
        <Button
          v-if="receipt.undo"
          type="button"
          variant="outline"
          size="sm"
          :disabled="busy"
          @click="undoVersion()"
          >Undo</Button
        >
      </div>
    </template>
    <template #submit>
      <Button type="submit" :disabled="!ready || busy || restoring !== null" :aria-busy="busy">
        <Spinner v-if="busy" aria-hidden="true" data-icon="inline-start" />{{ submit }}
      </Button>
    </template>
  </EditorDialog>
</template>
