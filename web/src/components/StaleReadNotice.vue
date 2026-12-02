<script setup lang="ts">
import { Alert, AlertAction, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'

defineProps<{ reason: string }>()
const emit = defineEmits<{ retry: [] }>()
</script>

<template>
  <Alert v-if="reason" variant="destructive">
    <AlertTitle>Showing the last successful read</AlertTitle>
    <AlertDescription>{{ reason }}</AlertDescription>
    <AlertAction>
      <Button type="button" variant="secondary" size="sm" @click="emit('retry')">Read again</Button>
    </AlertAction>
  </Alert>
</template>
