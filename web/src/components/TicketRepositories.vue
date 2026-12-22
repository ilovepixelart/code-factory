<script setup lang="ts">
import { computed } from 'vue'
import { Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel } from '@/components/ui/field'
import { Combobox, ComboboxItem } from '@/components/ui/combobox'
import RepositoryMenu from './RepositoryMenu.vue'

const { id, repositories } = defineProps<{ id: string; repositories: string[] }>()
const primary = defineModel<string>({ required: true })
const extra = defineModel<string[]>('extra', { required: true })
const selected = computed(() => (primary.value ? [primary.value, ...extra.value] : []))
function update(values: unknown) {
  if (!Array.isArray(values) || values.length > 32) return
  const names = values.filter(
    (name): name is string => typeof name === 'string' && repositories.includes(name),
  )
  primary.value = names[0] ?? ''
  extra.value = names.slice(1)
}
</script>
<template>
  <Field class="min-w-0">
    <FieldLabel v-if="repositories.length" :for="id">Repositories</FieldLabel>
    <span v-else class="text-sm font-medium">Repositories</span>
    <Combobox
      v-if="repositories.length"
      multiple
      :model-value="selected"
      class="min-w-0"
      @update:model-value="update($event)"
    >
      <RepositoryMenu
        :id="id"
        label="Repositories"
        :value="primary"
        :selection="selected.join(', ')"
        placeholder="Choose repositories"
      >
        <ComboboxItem
          v-for="name in repositories"
          :key="name"
          :value="name"
          :disabled="selected.length >= 32 && !selected.includes(name)"
        >
          <span
            aria-hidden="true"
            data-testid="repository-box"
            :data-selected="selected.includes(name)"
            class="flex size-4 shrink-0 items-center justify-center rounded-sm border border-input data-[selected=true]:border-ring data-[selected=true]:bg-ring **:text-primary-foreground!"
          >
            <HugeiconsIcon
              v-if="selected.includes(name)"
              :icon="Tick02Icon"
              class="size-3.5"
              data-testid="repository-check"
            />
          </span>
          <span class="break-all">{{ name }}</span>
        </ComboboxItem>
      </RepositoryMenu>
    </Combobox>
    <Button v-else as-child variant="outline"
      ><a :id="id" href="/repositories" target="_blank" rel="noopener">Add repository</a></Button
    >
  </Field>
</template>
