<script setup lang="ts">
import { Select, SelectItem } from '@/components/ui/select'
import { ref, computed, useId } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Button } from '@/components/ui/button'
import { Field, FieldLabel, FieldDescription } from '@/components/ui/field'
import { Input } from '@/components/ui/input'
import { Textarea } from '@/components/ui/textarea'
import { inputKind, readFields, writeField, title, type Option } from '@/lib/repositoryFields'

import { ask } from '@/lib/actions'
const props = defineProps<{ overrides: string[] }>()
const text = defineModel<string>({ required: true })
const id = useId()
const schema = useQuery({
  queryKey: ['project-options'],
  queryFn: ({ signal }) => ask<Option[]>('/api/project-options', signal),
  staleTime: Infinity,
})
const options = computed(() => schema.data.value ?? [])
const search = ref('')
const section = ref('checks')
const sections = computed(() => [...new Set(options.value.map((f) => f.section))])
const parsed = computed(() => readFields(text.value, options.value))
const advanced = ref(false)
const visible = computed(() => {
  const needle = search.value.trim().toLowerCase()
  return sections.value.flatMap((name) => {
    if (!needle && section.value !== name) return []
    const fields = options.value.filter(
      (f) =>
        f.section === name &&
        [f.key, title(f.key), f.description, name].join(' ').toLowerCase().includes(needle),
    )
    if (!fields.length) return []
    const entries = parsed.value?.filter((block) => block.name === name) ?? []
    const repeated = fields[0]?.repeated
    return [{ name, fields, repeated, entries: entries.length || repeated ? entries : [undefined] }]
  })
})
function choices(field: Option) {
  return inputKind(field) === 'flag' ? ['true', 'false'] : field.kind.slice(7).split(', ')
}
function remove(start: number, end: number) {
  const lines = text.value.split('\n')
  lines.splice(start, end - start)
  text.value = lines.join('\n')
}
</script>
<template>
  <div class="grid min-w-0 gap-4">
    <div class="flex flex-wrap items-center justify-between gap-2">
      <h4 class="font-semibold">Repository options</h4>
      <Button
        v-if="parsed && options.length"
        type="button"
        variant="outline"
        size="sm"
        @click="advanced = !advanced"
        >{{ advanced ? 'Use form' : 'Edit TOML' }}</Button
      >
    </div>
    <p v-if="schema.isPending.value" class="text-muted-foreground">Loading options…</p>
    <Field v-else-if="advanced || !parsed || !options.length">
      <FieldLabel :for="id">Repository configuration (TOML)</FieldLabel>
      <Textarea
        :id="id"
        :model-value="text"
        class="min-h-56 font-mono text-sm"
        :spellcheck="false"
        placeholder='[checks]&#10;fast = "pnpm test"'
        @update:model-value="text = String($event)"
      />
      <p v-if="!parsed" class="text-sm text-muted-foreground">
        Use the full editor to preserve custom formatting and multiline values.
      </p>
    </Field>
    <template v-else>
      <div class="grid gap-2 sm:grid-cols-[1fr_2fr]">
        <Select
          :model-value="section"
          aria-label="Settings section"
          class="w-full min-w-0"
          @update:model-value="section = String($event)"
          @change="search = ''"
        >
          <SelectItem v-for="name in sections" :key="name" :value="name">{{
            title(name)
          }}</SelectItem>
        </Select>
        <Input
          :model-value="search"
          aria-label="Search all settings"
          type="search"
          class="w-full min-w-0"
          :placeholder="'Search all ' + options.length + ' settings'"
          @update:model-value="search = String($event)"
        />
      </div>
      <div
        :key="section"
        class="grid max-h-[48vh] min-w-0 gap-5 overflow-auto overscroll-contain p-1"
      >
        <FieldDescription v-if="!visible.length"
          >Try another option name or clear the search.</FieldDescription
        >
        <section v-for="part in visible" :key="part.name" class="grid gap-3">
          <h5 v-if="search || part.repeated" class="font-medium">{{ title(part.name) }}</h5>
          <fieldset
            v-for="(block, i) in part.entries"
            :key="i"
            class="grid min-w-0 gap-x-5 gap-y-4 sm:grid-cols-2"
          >
            <div
              v-if="block && part.repeated"
              class="flex items-center justify-between sm:col-span-2"
            >
              <span>Entry {{ i + 1 }}</span
              ><Button
                type="button"
                size="sm"
                variant="ghost"
                @click="remove(block.start, block.end)"
                >Remove entry</Button
              >
            </div>
            <template v-for="(field, j) in part.fields" :key="field.key">
              <p
                v-if="field.group && field.group !== part.fields[j - 1]?.group"
                class="border-b pb-2 font-medium sm:col-span-2"
              >
                {{ field.group }}
              </p>
              <Field class="min-w-0 gap-1.5">
                <FieldLabel :for="id + part.name + i + field.key"
                  >{{ title(field.key) }}
                  <span
                    v-if="
                      props.overrides.includes(part.name + '.' + field.key) ||
                      props.overrides.includes(part.name)
                    "
                    class="text-sm text-muted-foreground"
                    >TOML override</span
                  ></FieldLabel
                >
                <Select
                  v-if="['flag', 'choice'].includes(inputKind(field))"
                  :id="id + part.name + i + field.key"
                  class="w-full min-w-0"
                  :model-value="block?.fields.get(field.key)?.value ?? ''"
                  @update:model-value="text = writeField(text, field, block, String($event))"
                >
                  <SelectItem value="">Use default</SelectItem>
                  <SelectItem v-for="choice in choices(field)" :key="choice" :value="choice">
                    {{
                      choice === 'true'
                        ? 'Enabled'
                        : choice === 'false'
                          ? 'Disabled'
                          : title(choice)
                    }}
                  </SelectItem>
                </Select>
                <Input
                  v-else
                  :id="id + part.name + i + field.key"
                  :type="inputKind(field) === 'number' ? 'number' : 'text'"
                  step="any"
                  :placeholder="field.example.replace(/^&quot;|&quot;$/g, '')"
                  :model-value="block?.fields.get(field.key)?.value ?? ''"
                  @update:model-value="text = writeField(text, field, block, String($event))"
                />
                <FieldDescription class="break-words text-sm">{{
                  field.description
                }}</FieldDescription>
              </Field>
            </template>
          </fieldset>
          <Button
            v-if="part.repeated"
            type="button"
            size="sm"
            variant="outline"
            class="justify-self-start"
            @click="text += (text ? '\n\n' : '') + '[[' + part.name + ']]'"
            >Add entry</Button
          >
        </section>
      </div>
    </template>
  </div>
</template>
