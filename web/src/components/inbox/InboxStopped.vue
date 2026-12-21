<script setup lang="ts">
import { computed } from 'vue'
import SectionCard from '../SectionCard.vue'
import { ItemGroup } from '@/components/ui/item'
import { PlayIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import type { InboxItem } from '../../lib/metrics'
import {
  actionKeys,
  agentHeading,
  itemHref as page,
  rowId,
  ticketApi,
  useInbox,
  useSectionPage,
} from './inbox'
import InboxNav from './InboxNav.vue'
import InboxRow from './InboxRow.vue'
import { haltWords } from '../../lib/format'
import { Button } from '@/components/ui/button'
import { Spinner } from '@/components/ui/spinner'

// Agents whose start or run needs another attempt.
const { items } = defineProps<{ items: InboxItem[] }>()
const title = computed(() => agentHeading(items))
const { now, busy, errors, run, primary } = useInbox()
const { paged, offset } = useSectionPage('stopped', () => items)
const { rows } = paged
</script>

<template>
  <SectionCard
    v-if="items.length"
    heading="inbox-stopped"
    :title="title"
    :count="items.length"
    description="open the ticket to investigate, then try again"
  >
    <ItemGroup class="gap-3">
      <template v-for="(item, n) in rows" :key="page(item)">
        <InboxRow
          :id="rowId('stopped', item)"
          :item="item"
          :now="now"
          :error="errors[actionKeys.stopped(item)] ?? ''"
          wrap
        >
          <template #actions>
            <!-- A failed start does not tell us the original permissions or launch options. -->
            <Button
              v-if="item.kind === 'start_failure'"
              as-child
              :variant="primary('stopped', offset + n)"
            >
              <RouterLink
                :to="page(item)"
                data-inbox-item="Review start options"
                :data-href="page(item)"
              >
                Review start options
              </RouterLink>
            </Button>
            <span v-else class="flex gap-2">
              <Button as-child variant="ghost"
                ><RouterLink :to="page(item)">Open ticket</RouterLink></Button
              >
              <Button
                type="button"
                :variant="primary('stopped', offset + n)"
                class="gap-1.5"
                :disabled="busy.has(actionKeys.stopped(item))"
                @click="
                  run(actionKeys.stopped(item), 'POST', `${ticketApi(item)}/runs`, {
                    permissions: 'bypassPermissions',
                    loop: true,
                  })
                "
              >
                <Spinner v-if="busy.has(actionKeys.stopped(item))" data-icon="inline-start" />
                <HugeiconsIcon
                  v-else
                  :icon="PlayIcon"
                  data-icon="inline-start"
                  aria-hidden="true"
                />Restart agent
              </Button>
            </span>
          </template>
          <p class="min-w-0 break-words text-sm text-muted-foreground">
            {{
              item.kind === 'start_failure'
                ? `Failed to start · ${item.reason}`
                : haltWords(item.reason)
            }}
          </p>
          <p v-if="item.note" class="min-w-0 break-words text-sm text-muted-foreground">
            {{ item.kind === 'start_failure' ? 'Last attempt ·' : 'Last run:' }} {{ item.note }}
          </p>
        </InboxRow>
      </template>
    </ItemGroup>
    <InboxNav section="stopped" :label="title.toLowerCase()" :paged="paged" />
  </SectionCard>
</template>
