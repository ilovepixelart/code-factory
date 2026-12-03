// Where delivery stands on the ticket page: a failed ship or merge with its reason, and what a
// merge at Review waits on. Pure, so the Status and Agent sections read one rule.

import type { Card } from './board'
import { span } from './format'

type Event = Card['delivery_event']

/** The delivery step that failed: `ship`, `merge`, or '' while none did. */
export function failedStep(event: Event): '' | 'ship' | 'merge' {
  if (event?.kind === 'ship_failed') return 'ship'
  return event?.kind === 'merge_failed' ? 'merge' : ''
}

/** `Ship failed 2m ago: <reason>`, from the failure's record and the time now (epoch seconds). */
export function failureWords(event: Event, now: number): string {
  const step = failedStep(event)
  if (!step || !event) return ''
  const ago = event.at === null ? '' : ` ${span(Math.max(0, now - event.at))} ago`
  const why = event.reason ? `: ${event.reason}` : ''
  return `${step === 'ship' ? 'Ship' : 'Merge'} failed${ago}${why}`
}

export interface MergeItem {
  done: boolean
  text: string
}

function checkItem(check: Card['check'], configured: boolean): MergeItem {
  if (!check) {
    return configured
      ? { done: false, text: 'Waiting for checks' }
      : { done: true, text: 'No board checks to wait for' }
  }
  const words = check.passed ? 'passed' : 'failed'
  return { done: check.passed, text: `Checks ${words} on ${check.commit.slice(0, 7)}` }
}

function findingItem(count: number | 'pending' | 'unavailable'): MergeItem {
  if (typeof count === 'string') {
    return {
      done: false,
      text: count === 'pending' ? 'Checking review findings' : 'Review findings unavailable',
    }
  }
  if (!count) return { done: true, text: 'No open review findings' }
  return { done: false, text: `${String(count)} review finding${count === 1 ? '' : 's'} open` }
}

/** What the merge of an open pull request waits on, each ticked or open. */
export function mergeItems(
  card: Card,
  findingsOpen: number | 'pending' | 'unavailable',
): MergeItem[] {
  const pull = card.pull
  if (pull?.state !== 'open') return []
  const noCI = pull.ci === 'none'
  return [
    pull.draft
      ? { done: false, text: 'Pull request is a draft' }
      : { done: true, text: 'Pull request open' },
    checkItem(card.check, Boolean(card.checks_configured)),
    {
      done: noCI || pull.ci === 'passed',
      text: noCI ? 'No CI checks reported' : `CI ${pull.ci || 'unknown'}`,
    },
    ...(!pull.head ? [{ done: false, text: 'Waiting for the pull request commit' }] : []),
    findingItem(findingsOpen),
  ]
}
