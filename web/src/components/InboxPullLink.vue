<script setup lang="ts">
import { Button } from '@/components/ui/button'

defineProps<{ url: string; head: string | undefined }>()
</script>

<template>
  <Button as-child variant="ghost" class="text-foreground transition-none">
    <a :href="url"
      >Open pull request <code v-if="head" :title="head">{{ head.slice(0, 8) }}</code></a
    >
  </Button>
  <span v-if="!head" class="text-sm text-muted-foreground"
    >Waiting for the pull request commit</span
  >
</template>
