<script setup lang="ts">
import { computed } from 'vue'
import StatusBadge from './StatusBadge.vue'

const { repo } = defineProps<{
  repo: {
    commit: string
    gates?: string[]
    main_status?: string
    environment_failed: boolean
    dependencies: string
  }
}>()

const status = computed(() => {
  if (repo.environment_failed) return 'Environment failed'
  if (!repo.commit) return 'Unavailable'
  if (repo.main_status === 'Failed' || repo.main_status === 'Passed') return repo.main_status
  if (repo.gates && !repo.gates.includes('Main')) return 'Not configured'
  return 'Unverified'
})
const guidance = computed(() => {
  if (
    repo.dependencies === 'Setup completed' &&
    !repo.environment_failed &&
    repo.main_status !== 'Failed'
  )
    return 'Check recorded for this commit'
  switch (status.value) {
    case 'Environment failed':
      return 'Inspect tools and setup.'
    case 'Failed':
      return 'Inspect the failure and retry.'
    case 'Unavailable':
      return 'Check the default branch.'
    case 'Not configured':
      return 'Set Main in Settings → Checks.'
    case 'Passed':
      return 'Current commit and settings.'
    default:
      return 'Use Inspect to verify this commit and settings.'
  }
})
</script>

<template>
  <div class="grid min-w-0 gap-1 text-sm wrap-anywhere">
    <p class="flex flex-wrap items-center gap-1.5">
      Main
      <StatusBadge :state="status.toLowerCase()" />
    </p>
    <p class="text-muted-foreground">{{ guidance }}</p>
  </div>
</template>
