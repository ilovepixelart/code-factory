import { computed, ref, watch } from 'vue'

export function useRepositoryGroup(ticket: { repository: string; parent: string }) {
  const extra = ref<string[]>([])
  const coordination = ref({ primary_first: false, scopes: {} })
  const targets = computed(() => [
    ticket.repository,
    ...extra.value.filter((repo) => repo !== ticket.repository),
  ])
  watch(
    () => [ticket.repository, ticket.parent],
    () => {
      extra.value = ticket.parent ? [] : extra.value.filter((item) => item !== ticket.repository)
    },
  )

  function resetGroup() {
    extra.value = []
    coordination.value = { primary_first: false, scopes: {} }
  }
  function groupPayload(body: object) {
    const { primary_first, scopes } = coordination.value
    return targets.value.length > 1
      ? {
          ...body,
          repository: undefined,
          repositories: targets.value,
          primary_first,
          scopes: Object.fromEntries(
            Object.entries(scopes).filter(([repo]) => targets.value.includes(repo)),
          ),
        }
      : body
  }
  return { resetGroup, groupPayload, extra, targets, coordination }
}
