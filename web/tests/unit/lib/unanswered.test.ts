import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { useQueryClient } from '@tanstack/vue-query'
import { Refused } from '@/lib/actions'
import { inQuery } from '../../support/query'
import { usePolledRead, useUnanswered } from '@/lib/queries'

beforeEach(() => {
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
})

test('updating one cached query does not rescan unrelated queries', () => {
  const shell = inQuery(useUnanswered)
  try {
    for (let id = 0; id < 100; id++) shell.client.setQueryData(['ticket', id], id)
    const scans = vi.spyOn(shell.client.getQueryCache(), 'getAll')
    for (let value = 0; value < 20; value++) shell.client.setQueryData(['ticket', 0], value)
    expect(scans).toHaveBeenCalledTimes(0)
    expect(shell.value.value).toEqual({ failing: false, since: null })
  } finally {
    shell.stop()
  }
})

test('the indicator tracks the oldest visible failed answer through recovery and removal', async () => {
  const shell = inQuery(useUnanswered)
  const cleanups: (() => void)[] = []
  const down = () => Promise.reject(new TypeError('offline'))
  try {
    shell.client.setQueryData(['older'], 'old', { updatedAt: 100 })
    shell.client.setQueryData(['newer'], 'new', { updatedAt: 200 })
    cleanups.push(
      shell.beside(() => {
        usePolledRead(['older'], down, false)
        usePolledRead(['newer'], down, false)
      }),
    )
    const leave = shell.beside(() => {
      usePolledRead(['unanswered'], down, false)
    })
    cleanups.push(leave)
    await vi.advanceTimersByTimeAsync(0)
    expect(shell.value.value).toEqual({ failing: true, since: 100 })
    shell.client.setQueryData(['older'], 'recovered')
    expect(shell.value.value).toEqual({ failing: true, since: 200 })
    shell.client.removeQueries({ queryKey: ['newer'] })
    expect(shell.value.value).toEqual({ failing: true, since: null })
    leave()
    expect(shell.value.value).toEqual({ failing: false, since: null })
  } finally {
    for (const stop of cleanups) stop()
    shell.stop()
  }
})

test('an existing observed error is included on mount and a board refusal clears it', async () => {
  const shell = inQuery(useQueryClient)
  let error: Error = new Error('offline')
  const stopPage = shell.beside(() => {
    usePolledRead(['visible'], () => Promise.reject(error), false)
  })
  await vi.advanceTimersByTimeAsync(0)
  const stopIndicator = shell.beside(() => {
    const indicator = useUnanswered()
    expect(indicator.value).toEqual({ failing: true, since: null })
    error = new Refused('board answered')
  })
  try {
    await shell.client.refetchQueries({ queryKey: ['visible'] })
    const stopCheck = shell.beside(() => {
      expect(useUnanswered().value).toEqual({ failing: false, since: null })
    })
    stopCheck()
  } finally {
    stopIndicator()
    stopPage()
    shell.stop()
  }
})
