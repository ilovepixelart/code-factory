<script setup lang="ts">
import { ref, useId } from 'vue'
import { useQueryClient } from '@tanstack/vue-query'
import { Button } from '@/components/ui/button'
import { Field, FieldError, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Spinner } from '@/components/ui/spinner'
import { post } from '../lib/actions'
import { keys } from '../lib/queryKeys'

defineProps<{ inline?: boolean }>()
const emit = defineEmits<{ tracked: [name: string] }>()
const client = useQueryClient()
const uid = useId()
const path = ref('')
const refusal = ref('')
const sending = ref(false)

async function track(): Promise<void> {
  if (!path.value.trim() || sending.value) return
  sending.value = true
  refusal.value = ''
  try {
    const tracked = await post<{ name: string }>('/api/repositories', { path: path.value.trim() })
    path.value = ''
    emit('tracked', tracked.name)
    await client.invalidateQueries({ queryKey: keys.repositories })
    await client.invalidateQueries({ queryKey: keys.board })
  } catch (error) {
    refusal.value = error instanceof Error ? error.message : String(error)
  } finally {
    sending.value = false
  }
}
</script>

<template>
  <component
    :is="inline ? 'div' : 'form'"
    class="mt-2 grid max-w-lg gap-4"
    @submit.prevent="track()"
  >
    <Field :data-invalid="refusal ? true : undefined">
      <FieldLabel :for="`${uid}-repository`">Repository folder</FieldLabel>
      <Input
        :id="`${uid}-repository`"
        :model-value="path"
        placeholder="Local repository path"
        autocomplete="off"
        :aria-invalid="refusal ? true : undefined"
        :aria-describedby="refusal ? `${uid}-repository-error` : undefined"
        @keydown.enter.prevent.stop="track()"
        @update:model-value="path = String($event)"
      />
      <FieldError v-if="refusal" :id="`${uid}-repository-error`">{{ refusal }}</FieldError>
    </Field>
    <Button
      class="justify-self-start"
      :type="inline ? 'button' : 'submit'"
      :disabled="sending || !path.trim()"
      @click="inline && track()"
    >
      <Spinner v-if="sending" data-icon="inline-start" />Track
    </Button>
  </component>
</template>
