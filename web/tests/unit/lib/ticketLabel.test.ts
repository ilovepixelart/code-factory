import { expect, test } from 'vitest'
import { ticketLabel } from '@/lib/ticketLabel'

test('uses repo labels without changing Jira references or ticket numbers', () => {
  expect(ticketLabel('frontend', 'CF-42', { frontend: 'FE' })).toBe('FE-42')
  expect(ticketLabel('unregistered', 'CF-42')).toBe('CF-42')
  expect(ticketLabel('frontend', 'PT-587', { frontend: 'FE' })).toBe('PT-587')
  expect(ticketLabel('frontend', 'CF-42', { frontend: 'WEB' })).toBe('WEB-42')
  expect(ticketLabel('frontend', 'CF-42', { frontend: 'CF' })).toBe('CF-42')
})
