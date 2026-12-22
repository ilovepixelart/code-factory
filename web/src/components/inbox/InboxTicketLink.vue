<script setup lang="ts">
import { useTicketLabel } from '@/lib/ticketLabel'
import type { InboxItem } from '../../lib/metrics'
import TicketHoverCard from '../TicketHoverCard.vue'

const { item } = defineProps<{ item: InboxItem }>()
const ticketLabel = useTicketLabel()
</script>

<template>
  <TicketHoverCard
    :repository="item.ticket?.repository ?? ''"
    :ticket="item.ticket?.id ?? ''"
    class="text-muted-foreground min-w-0 wrap-anywhere hover:underline"
    ><span class="font-mono">{{ ticketLabel(item.ticket?.repository, item.ticket?.id) }}</span>
    {{ item.ticket?.title }}</TicketHoverCard
  >
</template>
