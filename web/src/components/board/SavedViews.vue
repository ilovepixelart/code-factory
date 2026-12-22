<script setup lang="ts">
import { Folder01Icon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { ref, useId, watch } from 'vue'
import { useRoute } from 'vue-router'
import { confirm } from '@/lib/confirm'
import { refusalText } from '@/lib/notice'
import { useSavedViews, viewUrl } from '../../lib/savedViews'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { usePressed } from '../../lib/pressed'
import {
  Popover,
  PopoverContent,
  PopoverDescription,
  PopoverHeader,
  PopoverTitle,
  PopoverTrigger,
} from '@/components/ui/popover'
import MenuEmpty from '@/components/MenuEmpty.vue'
import { Field, FieldError, FieldLabel } from '@/components/ui/field'
import { Input } from '@/components/ui/input'

// The saved views: each a link to the board's address it was saved from, and a form that saves the
// address showing. The list is read again each time the popover opens.
const route = useRoute()
const { views, reading, readError, refresh, save, remove } = useSavedViews()
const open = ref(false)
const name = ref('')
const busy = ref(false)
const confirming = ref(false)
const writeError = ref('')
const status = ref('')
const { press, spins } = usePressed()
const uid = useId()
watch(open, (now) => {
  if (!now) return
  status.value = ''
  void refresh('inline')
})

async function change(run: () => Promise<string>): Promise<void> {
  if (busy.value) return
  busy.value = true
  writeError.value = ''
  status.value = ''
  try {
    status.value = await run()
  } catch (error) {
    writeError.value = refusalText(error)
  } finally {
    busy.value = false
  }
}

async function submit(): Promise<void> {
  const draft = name.value
  if (!draft.trim() || confirming.value) return
  const query = new URL(route.fullPath, location.origin).search.slice(1)
  await change(async () => {
    await save(draft, query)
    if (name.value === draft) name.value = ''
    return 'Saved view ' + draft.trim() + '.'
  })
}

async function erase(target: string): Promise<void> {
  if (busy.value || confirming.value || reading.value || readError.value) return
  confirming.value = true
  const accepted = await confirm(
    `Delete “${target}” for everyone in this workspace? Tickets stay unchanged.`,
    {
      title: 'Delete saved view',
      verb: 'Delete',
    },
  )
  confirming.value = false
  if (!accepted) return
  await change(async () => {
    await remove(target)
    return 'Deleted view ' + target + '.'
  })
}

// The confirmation lives in a separate portal. Cancel returns to the same row.
function stayOpen(event: Event) {
  if (confirming.value) event.preventDefault()
}
</script>

<template>
  <Popover v-model:open="open">
    <PopoverTrigger as-child>
      <Button type="button" variant="ghost" class="gap-1.5">
        <HugeiconsIcon :icon="Folder01Icon" data-icon="inline-start" aria-hidden="true" /><span
          class="max-sm:sr-only"
          >Views</span
        >
      </Button>
    </PopoverTrigger>
    <PopoverContent
      align="end"
      :collision-padding="12"
      :aria-describedby="`${uid}-scope`"
      class="max-h-(--reka-popover-content-available-height) w-80 overflow-y-auto overscroll-contain"
      @interact-outside="stayOpen($event)"
    >
      <PopoverHeader class="shrink-0">
        <PopoverTitle>Saved views</PopoverTitle>
        <PopoverDescription :id="`${uid}-scope`"
          >Save the current filters for everyone in this workspace.</PopoverDescription
        >
      </PopoverHeader>
      <output v-if="reading" aria-label="Saved view request" class="text-muted-foreground"
        >Loading saved views…</output
      >
      <div v-else-if="readError" class="flex shrink-0 flex-wrap items-center gap-2">
        <FieldError class="wrap-anywhere">{{ readError }}</FieldError>
        <Button type="button" variant="outline" size="sm" @click="refresh('inline')"
          >Read again</Button
        >
      </div>
      <MenuEmpty v-else-if="!views.length">No saved views yet.</MenuEmpty>
      <ul
        v-if="views.length"
        class="flex max-h-64 min-h-12 flex-col gap-1 overflow-y-auto overscroll-contain"
        aria-label="Saved views"
      >
        <li v-for="view in views" :key="view.name" class="flex items-center gap-2">
          <RouterLink
            :to="viewUrl(view)"
            :title="view.name"
            class="min-w-0 flex-1 py-1.5 wrap-anywhere hover:underline"
            @click="open = false"
            >{{ view.name }}</RouterLink
          >
          <Button
            type="button"
            variant="ghost"
            size="sm"
            :aria-label="`Delete view ${view.name}`"
            :disabled="busy || reading || !!readError"
            @click="press(`delete ${view.name}`, () => erase(view.name))"
            ><Spinner
              v-if="spins(`delete ${view.name}`, busy)"
              data-icon="inline-start"
            />Delete</Button
          >
        </li>
      </ul>
      <form class="flex shrink-0 flex-col gap-3" @submit.prevent="press('save', submit)">
        <Field>
          <FieldLabel :for="`${uid}-name`">View name</FieldLabel>
          <Input
            :id="`${uid}-name`"
            :model-value="name"
            @update:model-value="name = String($event)"
          />
        </Field>
        <FieldError v-if="writeError" class="wrap-anywhere">{{ writeError }}</FieldError>
        <output
          v-if="status"
          aria-label="Saved view update"
          class="text-muted-foreground wrap-anywhere"
          >{{ status }}</output
        >
        <Button type="submit" :disabled="busy || !name.trim()"
          ><Spinner v-if="spins('save', busy)" data-icon="inline-start" />Save view</Button
        >
      </form>
    </PopoverContent>
  </Popover>
</template>
