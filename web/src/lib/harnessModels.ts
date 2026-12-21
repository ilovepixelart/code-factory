import type { AgentList } from './roster'
import type { ConnectionList } from './connections'

// Connection-specific IDs only belong to that provider. The Codex login catalog is also
// available to the local Codex harness on the same account.
export function modelsByHarness(
  list: AgentList | null,
  connections: ConnectionList | null,
  models: Record<string, string[]>,
): Record<string, string[]> {
  const options = new Map<string, Set<string>>([['claude', new Set(['sonnet', 'opus', 'haiku'])]])
  for (const agent of list?.agents ?? []) {
    if (agent.connection || !agent.model) continue
    const choices = options.get(agent.runtime) ?? new Set<string>()
    choices.add(agent.model)
    options.set(agent.runtime, choices)
  }
  for (const connection of connections?.connections ?? []) {
    if (connection.kind !== 'codex-login') continue
    options.set(
      'codex',
      new Set([...(options.get('codex') ?? []), ...(models[connection.name] ?? [])]),
    )
  }
  return Object.fromEntries([...options].map(([runtime, choices]) => [runtime, [...choices]]))
}
