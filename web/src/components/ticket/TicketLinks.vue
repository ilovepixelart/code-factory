<script setup lang="ts">
import EmptyLine from '../EmptyLine.vue'
import SectionHeading from './SectionHeading.vue'
import { Cancel01Icon, PlusSignIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import { computed, nextTick, ref, useTemplateRef, watch } from 'vue'
import { act } from '../../lib/actions'
import { useBoardCards } from '../../lib/live'
import { STAGE_LABELS } from '../../lib/board'
import { announce, perform, refusalText } from '../../lib/notice'
import { ticketHref, type TicketView } from '../../lib/ticket'
import { useTicketLabel } from '@/lib/ticketLabel'
import { useTicketForm } from './context'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'
import { Empty, EmptyDescription, EmptyHeader } from '@/components/ui/empty'
import {
  Combobox,
  ComboboxAnchor,
  ComboboxEmpty,
  ComboboxInput,
  ComboboxItem,
  ComboboxList,
  ComboboxViewport,
} from '@/components/ui/combobox'
import { ToggleGroup, ToggleGroupItem } from '@/components/ui/toggle-group'
import { FieldError } from '@/components/ui/field'
import { LINK_KINDS, linkNotice, type LinkKind } from '@/lib/ticketLinks'
import LinkTarget from './LinkTarget.vue'

// The ticket's links by kind, and a combobox that finds a ticket to link.
const { repository, id, view } = defineProps<{
  repository: string
  id: string
  view: TicketView
}>()
// A link was added or removed and the views read again.
const emit = defineEmits<{ changed: [] }>()

const { busy, base, refresh, task, press, spins } = useTicketForm()

const linking = ref(false)
const linkKind = ref<LinkKind>('blocked_by')
const linkQuery = ref('')
const linkError = ref('')
const opener = useTemplateRef('opener')
const search = useTemplateRef<{ $el: HTMLElement }>('search')
const listOf = (text: unknown): string[] =>
  (typeof text === 'string' ? text : '')
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean)
// Only the titles on this ticket's page are scoped to the current repository.
const boardCards = useBoardCards()
const ticketLabel = useTicketLabel()
const repositoryOf = (other: string) =>
  view.linked[other]?.repository ??
  boardCards.value.get(other)?.repository ??
  (Object.hasOwn(view.titles, other) ? repository : undefined)
const labelOf = (other: string) => ticketLabel(repositoryOf(other), other)
const grouped = computed(() => {
  const label = view.card?.labels.find((item) => /^group-[a-f0-9]{12}$/.test(item))
  if (!label) return []
  return [...boardCards.value.values()].filter((item) => item.labels.includes(label))
})
const stageOf = (other: string): string => {
  const stage =
    boardCards.value.get(other)?.stage ?? view.linked[other]?.stage ?? view.stages_by_id[other]
  return stage === undefined ? '' : STAGE_LABELS[stage]
}
// The ticket's links by kind, from the ticket and its view: what each group lists and removes.
const linked = computed<Record<LinkKind, string[]>>(() => {
  const link = view.link
  return {
    parent: link?.parent ? [link.parent] : [],
    child: link?.child_ids ?? [],
    blocked_by: listOf(view.ticket.blocked_by),
    blocks: link?.blocks ?? [],
  }
})
const linkGroups = computed(() =>
  (
    [
      ['parent', 'Parent'],
      ['child', 'Children'],
      ['blocked_by', 'Blocked by'],
      ['blocks', 'Blocks'],
    ] as [LinkKind, string][]
  ).filter(([kind]) => linked.value[kind].length),
)
// The repository's tickets a link of the chosen kind could name: not this one, not one already
// linked that way, matched by id or title.
const linkMatches = computed(() => {
  const query = linkQuery.value.trim().toLowerCase()
  const taken = new Set([id, ...linked.value[linkKind.value]])
  const matches: [string, string][] = []
  for (const [other, original] of Object.entries(view.titles)) {
    if (taken.has(other)) continue
    const title = boardCards.value.get(other)?.title ?? original
    if (query && ![other, title, labelOf(other)].some((s) => s.toLowerCase().includes(query)))
      continue
    matches.push([other, title])
    if (matches.length === 8) break
  }
  return matches
})
watch([linkQuery, linkKind], () => {
  linkError.value = ''
})

// The picker takes the keyboard when it opens and gives it back to the button when it closes.
async function openLinking(): Promise<void> {
  linking.value = !linking.value
  linkQuery.value = ''
  linkError.value = ''
  if (!linking.value) return
  await nextTick()
  search.value?.$el.querySelector('input')?.focus()
}

function closeLinking(): void {
  linking.value = false
  void nextTick(() => opener.value?.$el.focus())
}

async function changeLink(kind: LinkKind, target: string, add: boolean) {
  const notice = linkNotice(kind, ticketLabel(repository, id), labelOf(target), add)
  const path = `${base.value}/links`
  const answer = add
    ? await act('POST', path, { kind, target })
    : await act('DELETE', `${path}/${encodeURIComponent(kind)}/${encodeURIComponent(target)}`)
  return { ...answer, notice }
}

async function addLink(target: string | undefined): Promise<void> {
  if (!target || busy.value) return
  await task(async () => {
    try {
      announce(await changeLink(linkKind.value, target, true))
      linkQuery.value = ''
      closeLinking()
      await refresh()
      emit('changed')
    } catch (error) {
      linkError.value = refusalText(error)
    }
  })
}

async function removeLink(kind: LinkKind, target: string): Promise<void> {
  await task(async () => {
    await perform(() => changeLink(kind, target, false), refresh)
    emit('changed')
  })
}
</script>

<template>
  <section v-if="grouped.length" class="mb-4 grid gap-2" aria-label="Repository progress">
    <strong class="text-sm"
      >Repository progress · {{ grouped.filter((item) => item.stage === 'merged').length }} of
      {{ grouped.length }} merged on this board</strong
    >
    <a
      v-for="item in grouped"
      :key="item.id"
      :href="ticketHref(item.repository, item.id)"
      class="flex flex-wrap justify-between gap-2 rounded-md p-2 text-sm hover:bg-muted"
      :aria-current="item.id === id ? 'page' : undefined"
    >
      <span>{{ item.repository }} · {{ ticketLabel(item.repository, item.id) }}</span>
      <span
        >{{ STAGE_LABELS[item.stage] }}
        {{
          item.runs.length
            ? '· Running'
            : item.blocked || item.open_questions || item.queue_reason === 'requires_owner'
              ? '· Needs attention'
              : item.check?.commit === item.head && item.check?.passed
                ? '· Checks passed'
                : ''
        }}</span
      >
    </a>
  </section>
  <section aria-labelledby="links-heading" class="@container/links">
    <div class="mb-2 flex items-center justify-between gap-3">
      <SectionHeading id="links-heading"> Links </SectionHeading>
      <Button
        ref="opener"
        type="button"
        variant="secondary"
        class="gap-1.5"
        :aria-expanded="linking"
        @click="openLinking()"
      >
        <HugeiconsIcon :icon="PlusSignIcon" data-icon="inline-start" aria-hidden="true" />Link a
        ticket
      </Button>
    </div>
    <div v-if="linking" class="mb-2 flex flex-col gap-2.5">
      <Combobox
        ignore-filter
        :open="linking"
        :reset-search-term-on-blur="false"
        @update:open="$event || closeLinking()"
      >
        <ToggleGroup
          type="single"
          orientation="horizontal"
          variant="outline"
          aria-label="Link kind"
          :model-value="linkKind"
          @update:model-value="$event && (linkKind = $event as LinkKind)"
        >
          <ToggleGroupItem v-for="[value, label] in LINK_KINDS" :key="value" :value="value">{{
            label
          }}</ToggleGroupItem>
        </ToggleGroup>
        <ComboboxAnchor>
          <ComboboxInput
            ref="search"
            v-model="linkQuery"
            aria-label="Find a ticket by id or title"
            placeholder="Find a ticket by id or title"
          />
        </ComboboxAnchor>
        <ComboboxList aria-label="Matching tickets">
          <ComboboxViewport>
            <ComboboxEmpty>No ticket matches.</ComboboxEmpty>
            <ComboboxItem
              v-for="[other, title] in linkMatches"
              :key="other"
              :value="other"
              @select.prevent="addLink(other)"
            >
              <LinkTarget :label="labelOf(other)" :title="title" :stage="stageOf(other)" />
            </ComboboxItem>
          </ComboboxViewport>
        </ComboboxList>
      </Combobox>
      <FieldError v-if="linkError">{{ linkError }}</FieldError>
    </div>
    <dl
      v-if="linkGroups.length"
      class="grid grid-cols-1 gap-x-3 gap-y-2 text-sm @md/links:grid-cols-[88px_minmax(0,1fr)]"
    >
      <template v-for="[kind, label] in linkGroups" :key="kind">
        <dt class="text-muted-foreground pt-0.5">
          {{ label }}
          <span v-if="kind === 'child' && view.link" class="text-muted-foreground block text-sm"
            >{{ view.link.children_done }} of {{ view.link.children }} done</span
          >
        </dt>
        <dd class="min-w-0">
          <ul :aria-label="label" class="grid min-w-0 gap-0.5">
            <li
              v-for="other in linked[kind]"
              :key="other"
              class="-mx-1.5 flex min-w-0 items-center gap-2 rounded-md px-1.5 py-0.5 hover:bg-foreground/5"
            >
              <RouterLink
                class="flex min-w-0 flex-1 underline-offset-4 hover:underline"
                :to="ticketHref(repositoryOf(other), other)"
              >
                <LinkTarget
                  :label="labelOf(other)"
                  :title="
                    view.linked[other]?.title ??
                    boardCards.get(other)?.title ??
                    view.titles[other] ??
                    ''
                  "
                  :stage="stageOf(other)"
                />
              </RouterLink>
              <Button
                type="button"
                variant="ghost"
                size="icon-xs"
                class="ml-auto"
                :aria-label="`Remove ${labelOf(other)} from ${label}`"
                :disabled="busy"
                @click="press(`${kind} ${other}`, () => removeLink(kind, other))"
              >
                <Spinner v-if="spins(`${kind} ${other}`, busy)" />
                <HugeiconsIcon v-else :icon="Cancel01Icon" aria-hidden="true" />
              </Button>
            </li>
          </ul>
        </dd>
      </template>
    </dl>
    <EmptyLine v-else>
      <Empty>
        <EmptyHeader>
          <EmptyDescription>No links yet.</EmptyDescription>
        </EmptyHeader>
      </Empty>
    </EmptyLine>
  </section>
</template>
