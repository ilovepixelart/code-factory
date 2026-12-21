export const IMPROVEMENTS_PATH = '/api/evals/improvements'
export const BENCHMARKS_PATH = '/api/evals/benchmarks'
export const FACTORY_DASHBOARD_PATH = '/api/factory/dashboard'
export const FACTORY_SCORERS_PATH = '/api/factory/scorers'
export const PULL_SERIES_PATH = '/api/factory/prs/series'

import type { RangeKey } from './analytics'

/** The cache key of each read. A key's first part is its family: invalidating `['sessions']`
 *  reaches every session list and every session's timeline. */
export const keys = {
  board: ['board'] as const,
  /** The repositories tickets can be filed in: tracked ones and those tickets name. */
  repositories: ['repositories'] as const,
  inboxCount: ['inbox', 'count'] as const,
  inbox: ['inbox', 'items'] as const,
  startupLog: ['startup-log'] as const,
  sessionLists: ['sessions', 'list'] as const,
  sessions: (address: string) => ['sessions', 'list', address] as const,
  sessionUsage: (where: string) => ['sessions', 'usage', where] as const,
  /** One timeline a session: how many entries it asks for is read inside its read. */
  session: (id: string) => ['sessions', 'timeline', id] as const,
  agents: ['agents', 'list'] as const,
  workers: ['health', 'workers'] as const,
  harnesses: ['agents', 'harnesses'] as const,
  connections: ['agents', 'connections'] as const,
  claudeAgents: ['agents', 'claude'] as const,
  scorers: ['agents', 'scorers'] as const,
  team: ['team'] as const,
  halt: ['agents', 'halt'] as const,
  memory: (address: string, repository = '') => ['memory', address, repository] as const,
  preview: (repository: string, ticket: string) => ['preview', repository, ticket] as const,
  ticketAddress: (id: string) => ['ticket-address', id] as const,
  ticket: (repository: string, id: string) => ['tickets', repository, id] as const,
  /** Under the ticket's key, so invalidating a ticket reaches its findings too. */
  findings: (repository: string, id: string) => ['tickets', repository, id, 'findings'] as const,
  factory: (path: string, range: RangeKey | null) => ['factory', path, range] as const,
  /** The same socket event updates the proposal count and its expanded evidence. */
  linkedFailures: (url: string) => ['factory', IMPROVEMENTS_PATH, 'failures', url] as const,
  flow: (range: string) => ['flow', range] as const,
  archive: (address: string) => ['archive', address] as const,
}
