<script setup lang="ts">
import { useTicketLabel } from '@/lib/ticketLabel'
import ContentCard from '../ContentCard.vue'
import SectionCard from '../SectionCard.vue'
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { useOverlay } from '@/lib/overlayHistory'
import { ScrollAreaRoot, ScrollAreaViewport } from 'reka-ui'
import { ScrollBar } from '@/components/ui/scroll-area'
import { FieldError } from '@/components/ui/field'
import { Spinner } from '@/components/ui/spinner'
import type { InboxItem } from '../../lib/metrics'
import { itemHref, questionKey, rowId, ticketApi, useInbox, useSectionPage } from './inbox'
import InboxAge from './InboxAge.vue'
import InboxAsk from './InboxAsk.vue'
import InboxNav from './InboxNav.vue'
import InboxTicketLink from './InboxTicketLink.vue'
import { Item, ItemContent, ItemHeader, ItemGroup } from '@/components/ui/item'
import { Button } from '@/components/ui/button'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
  AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { answerBody, recommendedOf } from '../../lib/questions'

// Questions an agent waits on, one card per ticket holding the questions of it on this page,
// each answered in place; the card is as old as its longest wait. Every question that recommends
// one choice can be answered with it in one go, after a confirm listing what is sent: an answer
// reaches its agent at once, so there is nothing to undo.
const { items, stale } = defineProps<{ items: InboxItem[]; stale: boolean }>()
const { now, run, busy } = useInbox()
const ticketLabel = useTicketLabel()

function recommendation(item: InboxItem) {
  const { ticket, question } = item
  const choice = recommendedOf(question)
  if (!ticket || !question || choice === null) return []
  return [
    {
      key: questionKey(item),
      label: ticketLabel(ticket.repository, ticket.id),
      repository: ticket.repository,
      address: ticketApi(item) + '/answers',
      body: answerBody(question, { choices: [choice] }),
      choice,
    },
  ]
}
type Recommendation = ReturnType<typeof recommendation>[number]
const batch = computed(() => items.flatMap(recommendation))
const current = computed(() => new Map(batch.value.map((entry) => [entry.key, entry])))
const confirming = useOverlay()
const reviewed = shallowRef<Recommendation[]>([])
const sending = ref(false)
const stopped = ref('')

function matches(entry: Recommendation): boolean {
  const latest = current.value.get(entry.key)
  return (
    latest?.address === entry.address &&
    latest.label === entry.label &&
    latest.body.document === entry.body.document &&
    latest.body.index === entry.body.index &&
    latest.body.question === entry.body.question &&
    latest.choice === entry.choice
  )
}
const changed = computed(
  () => stale || reviewed.value.length !== batch.value.length || !reviewed.value.every(matches),
)
const waiting = computed(() => sending.value || batch.value.some(({ key }) => busy.value.has(key)))

// Snapshot only the labels and payloads the owner is about to review. A live read
// may reorder the list, but it must never replace an answer in this dialog.
watch(
  confirming,
  (shown) => {
    if (shown) reviewed.value = batch.value
  },
  { flush: 'sync' },
)
watch(
  () => items.length,
  (count) => {
    if (!count) confirming.value = false
  },
)

let active = true
onBeforeUnmount(() => {
  active = false
})
async function acceptAll(): Promise<void> {
  if (waiting.value || changed.value) return
  const approved = reviewed.value
  sending.value = true
  stopped.value = ''
  confirming.value = false
  let sent = 0
  try {
    // Every write refreshes the Inbox. Check the next question against that
    // answer and stop if it changed or the previous request was refused.
    for (const entry of approved) {
      if (!active || stale || !matches(entry)) break
      if (!(await run(entry.key, 'POST', entry.address, entry.body))) break
      sent++
    }
    if (sent !== approved.length) {
      stopped.value = `Sent ${String(sent)} of ${String(approved.length)} answers. Review the remaining questions before sending more.`
    }
  } finally {
    sending.value = false
  }
}
const { paged, offset } = useSectionPage('questions', () => items)
const { rows } = paged

interface Card {
  first: InboxItem
  since: number | null
  asked: { item: InboxItem; index: number }[]
}

const cards = computed(() => {
  const byTicket = new Map<string, Card>()
  rows.value.forEach((item, n) => {
    const key = itemHref(item)
    const card = byTicket.get(key) ?? { first: item, since: null, asked: [] }
    card.asked.push({ item, index: offset.value + n })
    if (item.since !== null) card.since = Math.min(card.since ?? item.since, item.since)
    byTicket.set(key, card)
  })
  return [...byTicket.values()]
})
</script>

<template>
  <SectionCard
    v-if="items.length"
    heading="inbox-questions"
    title="Questions"
    :count="items.length"
    description="an agent waits for your answer"
  >
    <template v-if="batch.length || confirming" #action>
      <AlertDialog v-model:open="confirming">
        <AlertDialogTrigger as-child>
          <Button type="button" variant="outline" :disabled="waiting || stale">
            <Spinner v-if="sending" data-icon="inline-start" aria-hidden="true" />
            Accept {{ batch.length }} recommended
          </Button>
        </AlertDialogTrigger>
        <AlertDialogContent
          class="max-h-[calc(100dvh-2rem)] grid-rows-[auto_minmax(0,1fr)_auto] gap-4 data-[size=default]:sm:max-w-xl"
          @backdrop="confirming = false"
        >
          <AlertDialogHeader class="place-items-start text-left">
            <AlertDialogTitle
              >Send {{ reviewed.length }} recommended
              {{ reviewed.length === 1 ? 'answer' : 'answers' }}</AlertDialogTitle
            >
            <AlertDialogDescription
              >Each answer reaches its agent at once and cannot be undone.</AlertDialogDescription
            >
          </AlertDialogHeader>
          <!-- Name the focusable viewport itself. ScrollArea forwards attributes to its root. -->
          <ScrollAreaRoot type="auto" class="relative min-h-0 min-w-0 overflow-hidden border-y">
            <ScrollAreaViewport
              role="region"
              aria-label="Answers to review"
              class="size-full overscroll-contain focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-ring"
            >
              <dl class="grid grid-cols-1 divide-y pr-3 text-sm">
                <div v-for="entry in reviewed" :key="entry.key" class="py-3">
                  <dt class="text-muted-foreground wrap-anywhere">
                    <span class="mb-1 block font-medium text-foreground"
                      ><span class="font-mono">{{ entry.label }}</span> ·
                      {{ entry.repository }}</span
                    >
                    {{ entry.body.question }}
                  </dt>
                  <dd class="mt-1 font-medium wrap-anywhere">{{ entry.choice }}</dd>
                </div>
              </dl>
            </ScrollAreaViewport>
            <ScrollBar />
          </ScrollAreaRoot>
          <AlertDialogFooter class="flex-row flex-wrap justify-end">
            <FieldError v-if="changed" class="w-full"
              >Recommendations changed or could not be verified. Cancel and review the list
              again.</FieldError
            >
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction :disabled="changed || waiting" @click="acceptAll()">
              Send {{ reviewed.length }} {{ reviewed.length === 1 ? 'answer' : 'answers' }}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </template>
    <FieldError v-if="stopped">{{ stopped }}</FieldError>
    <ItemGroup>
      <ContentCard
        v-for="card in cards"
        :id="rowId('questions', card.first)"
        :key="itemHref(card.first)"
        role="listitem"
      >
        <Item class="min-w-0 gap-3 p-4">
          <ItemHeader class="min-w-0 items-start">
            <InboxTicketLink v-if="card.first.ticket" :item="card.first" /><span v-else
              >Ticket unavailable</span
            ><InboxAge :since="card.since" :now="now" />
          </ItemHeader>
          <ItemContent class="min-w-0">
            <InboxAsk
              v-for="entry in card.asked"
              :key="questionKey(entry.item)"
              :item="entry.item"
              :index="entry.index"
            />
          </ItemContent>
        </Item>
      </ContentCard>
    </ItemGroup>
    <InboxNav section="questions" label="questions" :paged="paged" />
  </SectionCard>
</template>
