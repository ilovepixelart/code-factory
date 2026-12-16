import { inject } from 'vue'
import { BOARD } from './live'

// Labels are for people. Routes, mutations and Git references keep the stable Factory ID.
export function ticketLabel(
  repository: string,
  id: string,
  prefixes?: Record<string, string>,
): string {
  if (!repository || !/^CF-[1-9][0-9]*$/.test(id)) return id
  const configured =
    prefixes && Object.hasOwn(prefixes, repository) ? prefixes[repository] : undefined
  return configured ? configured + id.slice(2) : id
}

export function useTicketLabel() {
  const live = inject(BOARD, undefined)
  return (repository?: string, id?: string) =>
    live?.board.value
      ? ticketLabel(repository ?? '', id ?? '', live.board.value.ticket_prefixes)
      : (id ?? '')
}
