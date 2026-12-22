<script setup lang="ts">
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { count } from '../../lib/format'
import type { Merged } from '../../lib/metrics'
import { HELD, heldList, notHeld, share } from '../../lib/shipped'
import { HugeiconsIcon } from '@hugeicons/vue'
import TileFigure from '../TileFigure.vue'
import EvidenceLink from './EvidenceLink.vue'
import { Card, CardDescription, CardFooter, CardHeader, CardTitle } from '@/components/ui/card'

// Whether what shipped held (CF-1215): for each way a merge did not, how many of the range's
// merges and their share, linked to Recently merged narrowed to them. A merge can count in more than one row.
const { merged } = defineProps<{ merged: Merged[] }>()

const route = useRoute()
const figures = computed(() =>
  HELD.map((held) => {
    const found = merged.filter((m) => notHeld(m, held.key)).length
    return {
      ...held,
      count: found,
      share: share(found, merged.length),
      to: heldList(route.query, held.key),
    }
  }),
)
</script>

<template>
  <Card role="region" aria-label="Whether it held" class="gap-2">
    <CardHeader>
      <CardTitle><h2>Merge quality</h2></CardTitle>
      <CardDescription>Across all tracked repositories</CardDescription>
    </CardHeader>
    <ul class="mx-6 grid flex-1 divide-y">
      <li
        v-for="f in figures"
        :key="f.key"
        :aria-label="f.title"
        class="grid grid-cols-[auto_1fr_auto] items-center gap-x-3 py-3"
      >
        <span
          class="rounded-lg bg-muted p-2"
          :class="f.count ? 'text-warning' : 'text-muted-foreground'"
        >
          <HugeiconsIcon :icon="f.icon" class="size-4" aria-hidden="true" />
        </span>
        <div>
          <p class="font-medium">{{ f.title }}</p>
          <CardFooter class="px-0 text-sm text-muted-foreground">
            <p v-if="merged.length">
              {{ f.share }}% of {{ merged.length }} merged<template v-if="f.count">
                ·
                <EvidenceLink
                  :to="f.to"
                  heading="merged-heading"
                  class="text-foreground"
                  :aria-label="`Show them · ${f.title}`"
                  >show them</EvidenceLink
                >
              </template>
            </p>
            <p v-else>no merge in this range</p>
          </CardFooter>
        </div>
        <TileFigure :value="count(f.count)" />
      </li>
    </ul>
  </Card>
</template>
