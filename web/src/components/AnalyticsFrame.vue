<script setup lang="ts">
import { computed } from 'vue'
import { repositoryScope } from '../lib/repositoryScope'
import { useRoute } from 'vue-router'
import { RANGES, rangeOf, rangeQuery, type RangeKey } from '../lib/analytics'
import AnalyticsTabs from './AnalyticsTabs.vue'
import { Button } from '@/components/ui/button'
import ActionAlert from '@/components/ActionAlert.vue'
import { AlertTitle } from '@/components/ui/alert'
import { Spinner } from '@/components/ui/spinner'
import ReadState from './ReadState.vue'
import { Tabs, TabsList, TabsTrigger } from '@/components/ui/tabs'

// Keep the range toolbar in place across tabs. Refresh progress fits in the gap below it
// without wrapping the toolbar. Failed reads keep the last figures visible beside a retry.
const {
  page,
  what,
  ready,
  failed = '',
  busy,
  ranged,
  note = '',
  shown = null,
} = defineProps<{
  /** The address of the page showing, one of `ANALYTICS_TABS`. */
  page: string
  what: string
  ready: boolean
  failed?: string
  busy?: boolean
  ranged?: boolean
  /** A line about how to read the page's figures, at the toolbar's right. */
  note?: string
  /** The range the figures on the page were read for: a failed read of another range says so. */
  shown?: RangeKey | null
}>()
const emit = defineEmits<{ retry: [] }>()
defineSlots<{ default?: () => unknown }>()

const route = useRoute()
const range = computed(() => rangeOf(route.query.range))
const words = (key: RangeKey): string => RANGES.find(([k]) => k === key)?.[1] ?? key
const notice = computed(() =>
  ranged && shown !== null && shown !== range.value
    ? `${failed}; still showing the last ${words(shown)}`
    : failed,
)
</script>

<template>
  <AnalyticsTabs :page="page" :query="rangeQuery(range)" />
  <div class="@container/analytics page-wide grid grid-cols-1 gap-6">
    <div data-analytics-toolbar class="relative flex min-h-8 flex-wrap items-center gap-3">
      <nav v-if="ranged" aria-label="Range">
        <Tabs :model-value="range" activation-mode="manual">
          <TabsList>
            <TabsTrigger v-for="[key, label] in RANGES" :key="key" :value="key" as-child>
              <RouterLink
                :to="{ path: page, query: rangeQuery(key) }"
                :aria-current="range === key ? 'page' : undefined"
                >{{ label }}</RouterLink
              >
            </TabsTrigger>
          </TabsList>
        </Tabs>
      </nav>
      <p v-else class="text-muted-foreground text-sm">Not limited to a range</p>
      <span v-if="repositoryScope" class="text-sm text-muted-foreground"
        >Across all repositories</span
      >
      <span
        v-if="ready && busy"
        :aria-hidden="!busy"
        class="absolute top-full left-0 flex h-6 items-center gap-2 text-sm text-muted-foreground"
        :data-reading="busy ? true : undefined"
        ><Spinner />Reading</span
      >
      <p v-if="note" class="wrap-anywhere text-muted-foreground ml-auto text-sm">{{ note }}</p>
    </div>
    <template v-if="ready">
      <ActionAlert v-if="failed" variant="destructive" data-factory-notice>
        <AlertTitle>{{ notice }}</AlertTitle>
        <template #action>
          <Button
            type="button"
            variant="secondary"
            size="sm"
            data-read-again
            @click="emit('retry')"
          >
            Read again
          </Button>
        </template>
      </ActionAlert>
      <slot />
    </template>
    <!-- p-0: the frame already holds the page margin. -->
    <ReadState
      v-else
      :key="range"
      restartable
      class="p-0"
      shape="tiles"
      :what="what"
      :failed="failed"
      @retry="emit('retry')"
    />
  </div>
</template>
