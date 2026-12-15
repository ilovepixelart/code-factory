<script setup lang="ts">
import ContentCard from '../ContentCard.vue'
import { share, windowWords, type ScorerCard } from '../../lib/factory'
import { rate } from '../../lib/scorers'
import { Item, ItemActions, ItemContent, ItemDescription, ItemTitle } from '@/components/ui/item'

// One scorer's results in the range: its question, the pass rate (yes over yes and no) as a whole
// percent, how many answers it gave over which window and, when it has one, the average score
// (0 to 1) as a whole percent.
// `detail` adds the yes, no and unclear counts the rate is made of.
const { card, detail, repository } = defineProps<{
  card: ScorerCard
  detail?: boolean
  /** Name the scorer's repository: when the cards span more than one. */
  repository?: boolean
}>()
</script>

<template>
  <ContentCard data-scorer role="listitem">
    <Item v-if="detail" key="item-1" class="h-full items-stretch p-5"
      ><ItemContent class="min-w-0 gap-4">
        <div class="flex flex-wrap items-start justify-between gap-3">
          <div class="min-w-0">
            <ItemTitle class="font-mono wrap-anywhere">{{ card.name }}</ItemTitle>
            <ItemDescription v-if="repository" data-repository class="wrap-anywhere">{{
              card.repository
            }}</ItemDescription>
          </div>
          <div class="text-right">
            <span class="text-sm text-muted-foreground">Pass rate</span>
            <p class="text-2xl font-semibold tabular-nums">{{ rate(card) }}</p>
          </div>
        </div>
        <ItemDescription class="wrap-anywhere">{{ card.question }}</ItemDescription>
        <div class="mt-auto grid gap-3">
          <div
            v-if="card.asked"
            aria-hidden="true"
            class="flex h-2 overflow-hidden rounded-full bg-muted"
          >
            <span class="bg-chart-3" :style="{ flex: card.yes }" />
            <span class="bg-chart-2" :style="{ flex: card.no }" />
            <span class="bg-muted-foreground/50" :style="{ flex: card.unclear }" />
          </div>
          <p data-counts class="flex flex-wrap gap-x-4 gap-y-1 tabular-nums">
            <span class="flex items-center gap-1.5"
              ><span class="size-2 rounded-full bg-chart-3" />{{ card.yes }} yes<span
                class="sr-only"
                >,
              </span></span
            >
            <span class="flex items-center gap-1.5"
              ><span class="size-2 rounded-full bg-chart-2" />{{ card.no }} no<span class="sr-only"
                >,
              </span></span
            >
            <span class="flex items-center gap-1.5"
              ><span class="size-2 rounded-full bg-muted-foreground/50" />{{
                card.unclear
              }}
              unclear</span
            >
          </p>
          <p class="border-t pt-3 text-muted-foreground">
            {{ card.asked }} {{ card.asked === 1 ? 'answer' : 'answers' }},
            {{ windowWords(card.window) }}
          </p>
          <p v-if="card.average_score !== null" data-average>
            average score {{ share(card.average_score, 1) }}
          </p>
        </div>
      </ItemContent>
    </Item>
    <Item v-else key="item-2" class="items-start py-3">
      <ItemContent class="min-w-0">
        <ItemTitle class="font-mono wrap-anywhere">{{ card.name }}</ItemTitle>
        <ItemDescription v-if="repository" data-repository class="wrap-anywhere">{{
          card.repository
        }}</ItemDescription>
        <ItemDescription class="wrap-anywhere">{{ card.question }}</ItemDescription>
        <div class="flex flex-col gap-0.5 text-muted-foreground">
          <p>
            {{ card.asked }} {{ card.asked === 1 ? 'answer' : 'answers' }},
            {{ windowWords(card.window) }}
          </p>
          <p v-if="card.average_score !== null" data-average>
            average score {{ share(card.average_score, 1) }}
          </p>
        </div>
      </ItemContent>
      <ItemActions>
        <p class="text-2xl font-semibold tabular-nums">{{ rate(card) }}</p>
      </ItemActions>
    </Item>
  </ContentCard>
</template>
