<script setup lang="ts">
import { useId } from 'vue'
import { Button } from '@/components/ui/button'
import { Textarea } from '@/components/ui/textarea'
import { Checkbox } from '@/components/ui/checkbox'
import { Field, FieldLabel } from '@/components/ui/field'
import SavedRepositoryGroups from './SavedRepositoryGroups.vue'

const { primary, repositories } = defineProps<{ primary: string; repositories: string[] }>()
const emit = defineEmits<{ primary: [name: string] }>()
const extra = defineModel<string[]>({ required: true })
const coordination = defineModel<{ primary_first: boolean; scopes: Record<string, string> }>(
  'coordination',
  { required: true },
)
const uid = useId()
function makePrimary(name: string) {
  extra.value = [primary, ...extra.value].filter((item) => item !== name)
  emit('primary', name)
}

function scope(repo: string, text: string) {
  coordination.value = {
    ...coordination.value,
    scopes: { ...coordination.value.scopes, [repo]: text },
  }
}
</script>
<template>
  <SavedRepositoryGroups
    v-if="primary"
    v-model="extra"
    :primary="primary"
    :repositories="repositories"
  />
  <template v-if="extra.length">
    <p class="text-sm text-muted-foreground">
      Each repository gets a linked ticket with its own budget and delivery settings. Repositories
      run in parallel by default.
    </p>
    <Field orientation="horizontal" class="items-start">
      <Checkbox
        :id="uid"
        aria-label="Primary first"
        :model-value="coordination.primary_first"
        @update:model-value="coordination = { ...coordination, primary_first: $event === true }"
      />
      <FieldLabel :for="uid" class="font-normal">
        Wait for {{ primary }} to reach Review with passing checks before starting the other tickets
        automatically.
      </FieldLabel>
    </Field>
    <Field v-for="(repo, index) in [primary, ...extra]" :key="repo" class="gap-1">
      <div class="flex items-center justify-between gap-2 text-sm">
        <FieldLabel :for="`${uid}-${index}`" class="break-all">{{ repo }}</FieldLabel>
        <span v-if="repo === primary" class="text-muted-foreground">Primary</span>
        <Button v-else type="button" variant="ghost" size="xs" @click="makePrimary(repo)"
          >Make primary</Button
        >
      </div>
      <Textarea
        :id="`${uid}-${index}`"
        :aria-label="'Scope for ' + repo"
        :model-value="coordination.scopes[repo] ?? ''"
        placeholder="Optional instructions for this repository"
        @update:model-value="scope(repo, String($event))"
      />
    </Field>
  </template>
</template>
