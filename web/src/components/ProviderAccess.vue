<script setup lang="ts">
import { computed } from 'vue'
import { useQuery } from '@tanstack/vue-query'
import { Button } from '@/components/ui/button'
import { ItemFooter } from '@/components/ui/item'
import { Spinner } from '@/components/ui/spinner'
import { ask, Refused } from '@/lib/actions'
import { gitProviders, hosts, linkedCount, type Provider } from '@/lib/gitProviders'

const { provider, disabled } = defineProps<{ provider: Provider; disabled: boolean }>()
interface Access {
  revision: string
  visible: number
  linked_visible: number
}
// Never contact a Git host on page load. Cache only counts and time for this saved revision.
const check = useQuery({
  queryKey: computed(() => ['provider-access', provider.id, provider.revision]),
  enabled: false,
  retry: false,
  queryFn: async ({ signal, queryKey }) => {
    const report = await ask<Access>(
      gitProviders + '/' + encodeURIComponent(String(queryKey[1])) + '/access',
      signal,
    )
    if (report.revision !== queryKey[2]) throw new Refused('Provider changed', 412)
    return report
  },
})
const checked = computed(() =>
  check.isError.value ? check.errorUpdatedAt.value : check.dataUpdatedAt.value,
)
const result = computed(() => {
  if (check.isError.value) {
    const error = check.error.value
    if (error instanceof Refused && error.status === 409)
      return 'Saved credentials unavailable. Edit this provider to reconnect.'
    if (error instanceof Refused && error.status === 403)
      return 'Sign in to Factory and check again.'
    if (error instanceof Refused && (error.status === 412 || error.status === 404))
      return 'Provider changed. Reload Git providers before checking again.'
    return 'Could not list repositories. Check the account, network and read access, then try again.'
  }
  const count = check.data.value?.visible
  if (!count) return 'No repositories visible. Check the account and read access.'
  return count === 1 ? '1 repository visible' : String(count) + ' repositories visible'
})
const linked = computed(() =>
  !check.isError.value && provider.repository_count ? check.data.value?.linked_visible : undefined,
)
</script>
<template>
  <ItemFooter class="flex-wrap border-t pt-3">
    <RouterLink
      v-if="provider.repository_count"
      :to="{ path: '/repositories', query: { provider: provider.id } }"
      class="font-medium underline underline-offset-4"
      >{{ linkedCount(provider.repository_count)
      }}<span class="sr-only">
        for {{ hosts[provider.host] }} {{ provider.namespace }}</span
      ></RouterLink
    >
    <span v-else class="text-muted-foreground">{{
      provider.repository_count === 0 ? 'No linked repositories' : 'Link count unavailable'
    }}</span>
    <Button
      type="button"
      size="sm"
      variant="ghost"
      :disabled="disabled || check.isFetching.value"
      @click="check.refetch({ cancelRefetch: false })"
    >
      <Spinner v-if="check.isFetching.value" aria-hidden="true" />
      {{ check.isFetching.value ? 'Checking…' : 'Check connection' }}
      <span class="sr-only"> for {{ hosts[provider.host] }} {{ provider.namespace }}</span>
    </Button>
    <output
      :aria-label="'Connection check for ' + provider.namespace"
      class="flex basis-full flex-wrap items-baseline justify-between gap-x-3 gap-y-1 wrap-anywhere empty:hidden"
      :aria-busy="check.isFetching.value"
    >
      <template v-if="checked">
        <span :class="{ 'text-destructive': check.isError.value }">
          {{ result }}
          <span v-if="linked !== undefined" class="block">
            Saved links found · {{ linked }} of {{ provider.repository_count }}
            <span v-if="linked < provider.repository_count" class="block font-medium"
              >Review read access or check for renamed repositories.</span
            >
          </span>
        </span>
        <span class="text-muted-foreground"
          >Last checked {{ new Date(checked).toLocaleString() }}</span
        >
      </template>
    </output>
  </ItemFooter>
</template>
