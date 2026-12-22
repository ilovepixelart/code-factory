import { computed, inject } from 'vue'
import { routeLocationKey, routerKey } from 'vue-router'
import { useQuery } from '@tanstack/vue-query'
import { ask } from './actions'
import { gitProviders, type Provider } from './gitProviders'
import { settled } from './overlayHistory'

export function useRepositorySources() {
  const route = inject(routeLocationKey, null)
  const router = inject(routerKey, null)
  const filter = computed(() => {
    const value = route?.query.provider
    return typeof value === 'string' ? value : ''
  })
  // Reading the local registry never contacts a Git host. Missing entries are unknown,
  // unlike an explicit null which means a locally registered checkout.
  const sources = useQuery({
    queryKey: ['repository-sources'],
    queryFn: async ({ signal }) => {
      const data = await ask<Record<string, string | null>>('/api/repository-sources', signal)
      return new Map(Object.entries(data))
    },
    refetchInterval: 30000,
  })
  const providers = useQuery({
    queryKey: ['git-providers'],
    enabled: () => !!filter.value,
    queryFn: ({ signal }) => ask<Provider[]>(gitProviders, signal),
  })
  const account = computed(() => providers.data.value?.find((item) => item.id === filter.value))
  const source = (name: string) => sources.data.value?.get(name)
  const unavailable = computed(
    () => sources.isError.value || (!!filter.value && providers.isError.value),
  )
  function refreshSources() {
    void sources.refetch()
    if (filter.value) void providers.refetch()
  }
  async function showAll() {
    if (!filter.value) return
    // Wait for the clone dialog to release its history entry before clearing the filter.
    await settled()
    if (route?.path === '/repositories') await router?.replace('/repositories')
  }
  return {
    filter,
    account,
    tracked: computed(() => Array.from(sources.data.value?.keys() ?? [])),
    source,
    unavailable,
    refreshSources,
    showAll,
    loading: computed(
      () => sources.isPending.value || (!!filter.value && providers.isPending.value),
    ),
  }
}
