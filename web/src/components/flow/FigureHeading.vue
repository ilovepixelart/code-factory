<script setup lang="ts">
import type { RouteLocationRaw } from 'vue-router'
import { CardDescription, CardHeader } from '@/components/ui/card'
import EvidenceLink from './EvidenceLink.vue'
import TileFigure from '../TileFigure.vue'

const {
  name,
  value,
  to,
  heading = 'merged-heading',
  emphasized,
} = defineProps<{
  name: string
  value: string | null
  to: RouteLocationRaw | null
  heading?: string
  emphasized?: boolean
}>()
</script>

<template>
  <EvidenceLink v-if="to" :to="to" :heading="heading" tile>
    <CardHeader class="relative z-10">
      <CardDescription
        class="text-foreground underline underline-offset-4"
        :class="{ 'font-medium': emphasized }"
        >{{ name }}</CardDescription
      >
      <TileFigure :value="value" />
    </CardHeader>
  </EvidenceLink>
  <CardHeader v-else>
    <CardDescription :class="{ 'font-medium text-foreground': emphasized }">{{
      name
    }}</CardDescription>
    <TileFigure :value="value" />
  </CardHeader>
</template>
