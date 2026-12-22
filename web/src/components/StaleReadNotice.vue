<script setup lang="ts">
import ActionAlert from '@/components/ActionAlert.vue'
import { AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

defineProps<{ reason: string }>()
const emit = defineEmits<{ retry: [] }>()
</script>

<template>
  <ActionAlert v-if="reason" variant="destructive">
    <AlertTitle>Showing the last successful read</AlertTitle>
    <AlertDescription>{{ reason }}</AlertDescription>
    <template #action>
      <Button type="button" variant="secondary" size="sm" @click="emit('retry')">Read again</Button>
    </template>
  </ActionAlert>
</template>
