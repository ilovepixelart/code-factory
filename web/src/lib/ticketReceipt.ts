import { inject, nextTick } from 'vue'
import { routerKey } from 'vue-router'
import { BOARD } from './live'
import { announce, notice } from './notice'
import { ticketHref } from './ticket'
import { useTicketLabel } from './ticketLabel'

export function useTicketReceipt() {
  const live = inject(BOARD)
  const router = inject(routerKey, null)
  const ticketLabel = useTicketLabel()

  // An accepted ticket stays accepted even if the next board read fails.
  async function refreshAfterCreate(
    id: string | undefined,
    repository: string,
    count: number,
    restored: boolean,
  ) {
    if (id) {
      const verb = restored ? 'Restored' : 'Created'
      const label = ticketLabel(repository, id)
      const message = count > 1 ? `Created ${String(count)} linked tickets` : `${verb} ${label}`
      announce(
        { notice: message, undo: null },
        {
          label: `Open ${label}`,
          run: () => void router?.push(ticketHref(repository, id)),
        },
      )
    }
    const follow = notice.follow
    const refreshed = await live?.refresh().then(
      () => !live.failed.value && !live.refused.value,
      () => false,
    )
    if (refreshed === false && follow && notice.follow === follow) {
      announce({ notice: notice.text + '. Board refresh failed.', undo: null }, follow)
    }
    await nextTick()
    if (id && /^CF-[0-9]+$/.test(id) && notice.follow === follow)
      document.querySelector(`[data-ticket="${id}"]`)?.scrollIntoView({ block: 'nearest' })
  }

  return { ticketLabel, refreshAfterCreate }
}
