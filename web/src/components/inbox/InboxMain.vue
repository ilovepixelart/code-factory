<script setup lang="ts">
import { useTicketLabel } from '@/lib/ticketLabel'
import { computed } from 'vue'
import ContentCard from '../ContentCard.vue'
import SectionCard from '../SectionCard.vue'
import { short } from '../../lib/format'
import type { InboxItem } from '../../lib/metrics'
import { ticketHref } from '../../lib/ticket'
import { rowId, useInbox, useSectionPage } from './inbox'
import InboxAge from './InboxAge.vue'
import InboxNav from './InboxNav.vue'
import StackTrace from '../ai/StackTrace/StackTrace.vue'
import { Button } from '@/components/ui/button'
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemFooter,
  ItemGroup,
} from '@/components/ui/item'

// A default branch whose own run failed (CF-1251): the step, the commit and the log's last lines
// as a stack trace, the merge the search named. Nothing waits on it; it leaves once a run passes.
const { items } = defineProps<{ items: InboxItem[] }>()
const { now, primary } = useInbox()
const ticketLabel = useTicketLabel()
const { paged, offset } = useSectionPage('main', () => items)
const { rows } = paged

const groups = computed(() =>
  [false, true]
    .map((health) => ({
      health,
      count: items.filter((item) => Boolean(item.main?.health) === health).length,
      entries: rows.value
        .map((item, n) => ({ item, n }))
        .filter(({ item }) => Boolean(item.main?.health) === health),
    }))
    .filter((group) => group.entries.length),
)

function headline(main: NonNullable<InboxItem['main']>): string {
  const prefix = 'before any step: '
  if (main.step.startsWith(prefix)) {
    return `${main.repository}: ${main.step.slice(prefix.length)} (${short(main.commit)})`
  }
  return `${main.repository}: ${main.step || 'the run'} ${main.reason?.trim() ? main.reason : 'failed'} at ${short(main.commit)}`
}
</script>

<template>
  <SectionCard
    v-for="group in groups"
    :key="String(group.health)"
    :heading="group.health ? 'inbox-health' : 'inbox-main'"
    :title="group.health ? 'Health' : 'Failing main'"
    :count="group.count"
    :description="
      group.health
        ? 'Check the environment and rerun the default branch check.'
        : 'The default branch check failed.'
    "
  >
    <ItemGroup class="gap-3">
      <template v-for="{ item, n } in group.entries" :key="rowId('main', item)">
        <ContentCard :id="rowId('main', item)" role="listitem">
          <Item class="py-3">
            <ItemContent>
              <strong v-if="item.main?.health"
                >Health · {{ item.main.factory_id || 'Local' }} ·
                {{
                  item.main.step === 'setup'
                    ? 'Dependency setup failed'
                    : 'Check environment needs attention'
                }}</strong
              >
              <StackTrace
                v-if="item.main"
                :error="headline(item.main)"
                :frames="item.main?.tail ? item.main.tail.split('\n') : []"
                label="Last lines of the log"
              />
            </ItemContent>
            <ItemActions><InboxAge :since="item.since" :now="now" /></ItemActions>
            <ItemFooter>
              <ItemDescription class="flex min-w-0 flex-wrap items-center gap-2">
                <span v-if="item.main?.broken_by"
                  >Broken by merge
                  <span class="font-mono">{{ short(item.main.broken_by) }}</span></span
                >
                <span class="font-mono min-w-0 break-all">{{ item.main?.log }}</span>
              </ItemDescription>
              <Button v-if="item.main?.ticket" as-child :variant="primary('main', offset + n)"
                ><RouterLink :to="ticketHref(item.main.repository, item.main.ticket)"
                  >Open {{ ticketLabel(item.main.repository, item.main.ticket) }}</RouterLink
                ></Button
              >
            </ItemFooter>
          </Item>
        </ContentCard>
      </template>
    </ItemGroup>
  </SectionCard>
  <InboxNav v-if="items.length" section="main" label="failing branches" :paged="paged" />
</template>
