<script setup lang="ts">
import { pluginName, type Detail, type Catalog } from '@/lib/pluginPicker'
import { Checkbox } from '@/components/ui/checkbox'
import { Button } from '@/components/ui/button'
defineProps<{
  path: string
  selected: boolean
  disabled: boolean
  busy: boolean
  detail: Detail | undefined
  projects: Record<string, Catalog>
}>()
defineEmits<{ toggle: []; inspect: [] }>()
const stages = defineModel<string[]>('stages', { required: true })
function toggleStage(stage: string) {
  const current = stages.value
  if (current.length === 1 && current.includes(stage)) return
  stages.value = current.includes(stage)
    ? current.filter((value) => value !== stage)
    : [...current, stage]
}
</script>
<template>
  <Checkbox
    :aria-label="path"
    :model-value="selected"
    :disabled="disabled || (!!detail?.blocked && !selected)"
    @update:model-value="$emit('toggle')"
  />
  <div class="min-w-0 flex-1">
    <p class="truncate text-sm font-medium">{{ path.split('/').at(-2) }}</p>
    <p class="truncate text-sm text-muted-foreground" :title="path">
      {{ pluginName(path) }}
      {{ detail?.dependencies ? '· Check dependencies' : '' }}
    </p>
    <p
      v-if="detail?.description"
      class="line-clamp-2 text-sm text-muted-foreground"
      :title="detail?.description"
    >
      {{ detail?.description }}
    </p>
    <p class="text-sm text-muted-foreground">
      {{
        Object.keys(projects)
          .filter((repo) => projects[repo]?.paths.includes(path))
          .join(' · ')
      }}
    </p>
    <div
      v-if="selected"
      class="mt-2 flex flex-wrap gap-1"
      role="group"
      :aria-label="'Stages for ' + path"
    >
      <Button
        type="button"
        size="xs"
        :disabled="busy"
        :variant="!stages.length ? 'secondary' : 'outline'"
        :aria-pressed="!stages.length"
        @click="stages = []"
        >All stages</Button
      >
      <Button
        v-for="stage in ['spec', 'build', 'review']"
        :key="stage"
        type="button"
        size="xs"
        class="capitalize"
        :disabled="busy"
        :variant="stages.includes(stage) ? 'secondary' : 'outline'"
        :aria-pressed="stages.includes(stage)"
        @click="toggleStage(stage)"
        >{{ stage }}</Button
      >
    </div>
  </div>
  <Button
    type="button"
    variant="ghost"
    size="sm"
    :disabled="busy || !!detail?.blocked"
    :aria-label="'Preview ' + path"
    @click="$emit('inspect')"
    >Preview</Button
  >
</template>
