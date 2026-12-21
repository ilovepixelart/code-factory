<script setup lang="ts">
import { computed } from 'vue'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { Market } from '@/lib/pluginSkills'

const props = defineProps<{ item: Market; current: boolean; busy: boolean }>()
const emit = defineEmits<{ browse: []; disconnect: [] }>()
const repositories = computed(() => Object.keys(props.item.projects))
</script>

<template>
  <div
    role="group"
    :aria-label="item.name"
    :aria-current="current || undefined"
    class="flex flex-wrap items-center gap-3 border-t py-3"
  >
    <div class="min-w-0 flex-1 basis-56">
      <div class="flex flex-wrap items-center gap-2">
        <strong class="wrap-anywhere">{{ item.name }}</strong>
        <Badge variant="secondary"
          >{{ repositories.length }}
          {{ repositories.length === 1 ? 'repository' : 'repositories' }}</Badge
        >
        <Badge v-if="current" variant="outline">Viewing</Badge>
      </div>
      <p class="mt-1 wrap-anywhere text-sm text-muted-foreground">
        {{ item.source || 'Checkout unavailable' }}
      </p>
      <p v-if="repositories.length" class="mt-1 text-sm wrap-anywhere">
        {{ repositories.join(' · ') }}
      </p>
    </div>
    <Button type="button" size="sm" variant="secondary" :disabled="busy" @click="emit('browse')"
      >Browse skills</Button
    >
    <Button
      v-if="!repositories.length"
      type="button"
      size="sm"
      variant="ghost"
      :disabled="busy"
      @click="emit('disconnect')"
      >Disconnect</Button
    >
  </div>
</template>
