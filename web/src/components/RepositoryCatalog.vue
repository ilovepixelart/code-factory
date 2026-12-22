<script setup lang="ts">
import { computed, ref, type ComponentPublicInstance } from 'vue'
import { ComboboxVirtualizer } from 'reka-ui'
import { Tick02Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import RepositoryMenu from './RepositoryMenu.vue'
import { Field, FieldLabel } from '@/components/ui/field'
import { Combobox, ComboboxItem, ComboboxItemIndicator } from '@/components/ui/combobox'

const { urls, loading, disabled } = defineProps<{
  urls: string[]
  loading: boolean
  disabled: boolean
}>()
const origin = defineModel<string>({ required: true })
const query = ref('')
const matches = computed(() => {
  const term = query.value.trim().toLowerCase()
  return term ? urls.filter((url) => decodeURIComponent(url).toLowerCase().includes(term)) : urls
})
function label(url: string) {
  return decodeURIComponent(url.replace(/^https:\/\/[^/]+\//, ''))
}
// A long namespace can wrap on phones. Measure actual rows so adjacent options never overlap.
function measureRow(
  el: Element | ComponentPublicInstance | null,
  measure: (row: HTMLElement | null) => void,
) {
  if (el instanceof HTMLElement && el.isConnected) measure(el.parentElement)
}
function filter(value: string) {
  query.value = value
  origin.value = ''
}
</script>
<template>
  <Field class="min-w-0 gap-1.5">
    <FieldLabel for="managed-origin">Repository</FieldLabel>
    <Combobox
      :model-value="origin"
      :disabled="disabled || loading || !urls.length"
      :reset-search-term-on-select="false"
      :reset-search-term-on-blur="false"
      ignore-filter
      required
      class="min-w-0"
      @update:open="query = ''"
      @update:model-value="origin = String($event)"
    >
      <RepositoryMenu
        id="managed-origin"
        label="Repository"
        :value="origin"
        :selection="loading ? '' : label(origin)"
        :placeholder="loading ? 'Loading repositories…' : 'Choose repository'"
        :query="query"
        @filter="filter($event)"
      >
        <ComboboxVirtualizer
          v-if="matches.length > 50"
          v-slot="{ option, virtualizer }"
          :options="matches"
          :estimate-size="32"
        >
          <ComboboxItem :value="option" :data-value="option">
            <span :ref="(el) => measureRow(el, virtualizer.measureElement)" class="wrap-anywhere">{{
              label(option)
            }}</span>
            <ComboboxItemIndicator
              ><HugeiconsIcon :icon="Tick02Icon" aria-hidden="true"
            /></ComboboxItemIndicator>
          </ComboboxItem>
        </ComboboxVirtualizer>
        <template v-else>
          <ComboboxItem v-for="url in matches" :key="url" :value="url" :data-value="url">
            <span class="wrap-anywhere">{{ label(url) }}</span>
            <ComboboxItemIndicator
              ><HugeiconsIcon :icon="Tick02Icon" aria-hidden="true"
            /></ComboboxItemIndicator>
          </ComboboxItem>
        </template>
      </RepositoryMenu>
    </Combobox>
  </Field>
</template>
