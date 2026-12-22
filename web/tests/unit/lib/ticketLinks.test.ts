import { expect, test } from 'vitest'
import { linkNotice } from '@/lib/ticketLinks'

test.each([
  ['parent', 'FE-2 is the parent of APP-1', 'FE-2 is no longer the parent of APP-1'],
  ['child', 'APP-1 is the parent of FE-2', 'APP-1 is no longer the parent of FE-2'],
  ['blocked_by', 'APP-1 is blocked by FE-2', 'APP-1 is no longer blocked by FE-2'],
  ['blocks', 'FE-2 is blocked by APP-1', 'FE-2 is no longer blocked by APP-1'],
] as const)('confirming a %s link names each side in the right order', (kind, added, removed) => {
  expect(linkNotice(kind, 'APP-1', 'FE-2', true)).toBe(added)
  expect(linkNotice(kind, 'APP-1', 'FE-2', false)).toBe(removed)
})
