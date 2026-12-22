<script setup lang="ts">
import SectionHeading from './SectionHeading.vue'
import { computed, ref } from 'vue'
import { vRendered } from '../../lib/rendered'
import { useSectionLevel } from './context'
import { DOCUMENT_LABELS, type TicketView } from '../../lib/ticket'
import DisclosureButton from '@/components/DisclosureButton.vue'
import { Collapsible, CollapsibleContent } from '@/components/ui/collapsible'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'

// The ticket's documents as tabs in writing order (CF-846, CF-835): Requirements, Mock for a ticket
// labelled ui, Spec and UAT, a tab for each one written. Mock files also count
// as content. A blank document may already have a version in the ticket store.
const { repository, id, view } = defineProps<{
  repository: string
  id: string
  view: TicketView
}>()

type Document = TicketView['documents'][number]
// A document's own h1 sits one level under this section's heading.
const level = useSectionLevel()
const documentTop = computed(() => level.value + 1)

/** A document is written once it has text, or, for the mock, a file under mock/ (CF-835). */
function documentWritten(d: Document): boolean {
  return Boolean(d.html) || Boolean(d.files?.length)
}

function documentLabel(d: Document): string {
  return DOCUMENT_LABELS[d.stage] ?? d.stage
}

const written = computed(() => view.documents.filter(documentWritten))
const unwritten = computed(() => view.documents.filter((d) => !documentWritten(d)))

const IMAGE = /\.(png|jpe?g|gif|webp)$/i

/** Whether the board draws a mock file as an image: the types its mock route answers. */
function isImage(file: string): boolean {
  return IMAGE.test(file)
}

function mockHref(file: string): string {
  return `/api/tickets/${encodeURIComponent(repository)}/${encodeURIComponent(id)}/mock/${encodeURIComponent(file)}`
}

const firstDocument = computed(() => written.value[0]?.stage)
// The tab picked, while that document is still written; the first one otherwise.
const picked = ref('')
const shown = computed({
  get: () =>
    written.value.some((d) => d.stage === picked.value)
      ? picked.value
      : (firstDocument.value ?? ''),
  set: (stage: string | number) => {
    picked.value = String(stage)
  },
})
</script>

<template>
  <section
    v-if="view.documents.length"
    class="min-w-0 wrap-anywhere"
    aria-labelledby="documents-heading"
  >
    <SectionHeading id="documents-heading" class="mb-2"> Documents </SectionHeading>
    <Tabs v-if="written.length" v-model="shown" class="min-w-0">
      <TabsList variant="line" class="max-w-full flex-wrap justify-start h-auto!">
        <TabsTrigger v-for="d in written" :key="d.stage" :value="d.stage">{{
          documentLabel(d)
        }}</TabsTrigger>
      </TabsList>
      <TabsContent v-for="d in written" :key="d.stage" :value="d.stage" class="mt-2 min-w-0">
        <div
          v-if="d.html"
          v-rendered:[documentTop]="d.html"
          data-ticket-document
          class="typeset typeset-doc min-w-0 max-w-full overflow-x-auto"
        ></div>
        <ul v-if="d.files?.length" class="mt-3 grid gap-3" aria-label="Mock files">
          <li v-for="file in d.files" :key="file" class="grid gap-1">
            <span class="font-mono text-sm">{{ file }}</span>
            <img
              v-if="isImage(file)"
              :src="mockHref(file)"
              :alt="file"
              class="max-w-full rounded-xl border border-border"
            />
          </li>
        </ul>
      </TabsContent>
    </Tabs>
    <Collapsible
      v-if="unwritten.length"
      :unmount-on-hide="false"
      aria-label="How to add documents"
      class="mt-2"
    >
      <DisclosureButton size="xs">How to add documents</DisclosureButton>
      <CollapsibleContent class="mt-2 grid gap-2 text-sm">
        <p>
          Agents can write documents for their stage. To add one yourself, use Factory’s MCP tools
          as the owner. Check <code>get_ticket</code> for ticket <code>{{ id }}</code
          >, then use <code>write_document</code> with a name below and your Markdown. Include the
          current version when replacing a document.
        </p>
        <ul class="grid gap-1" aria-label="Available document names">
          <li v-for="d in unwritten" :key="d.stage" class="flex flex-wrap items-baseline gap-x-2">
            {{ documentLabel(d) }}
            <code class="text-muted-foreground">{{ d.stage }}</code>
          </li>
        </ul>
      </CollapsibleContent>
    </Collapsible>
  </section>
</template>
