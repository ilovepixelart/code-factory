<script setup lang="ts">
import { computed, nextTick } from 'vue'
import { useLink, type RouteLocationRaw } from 'vue-router'

// A real link for copying and opening separately. Same-page activation also brings the table
// into view, including when its filter already matches and the router does not change the URL.
const props = defineProps<{ to: RouteLocationRaw; heading: string; tile?: boolean }>()
defineSlots<{ default: () => unknown }>()
const link = useLink({ to: computed(() => props.to) })
async function follow(event: MouseEvent): Promise<void> {
  await link.navigate(event)
  if (!event.defaultPrevented) return
  await nextTick()
  const target = document.getElementById(props.heading)
  target?.setAttribute('tabindex', '-1')
  target?.focus({ preventScroll: true })
  target?.scrollIntoView({ block: 'start' })
}
</script>

<template>
  <a
    :href="link.href.value"
    :class="tile ? 'after:absolute after:inset-0' : 'underline underline-offset-4'"
    @click="follow($event)"
    ><slot
  /></a>
</template>
