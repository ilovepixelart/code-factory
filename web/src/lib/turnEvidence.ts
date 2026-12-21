import type { Entry } from './sessions'

// Only fixed labels and event coordinates leave this projection. Tool names and
// payloads may be redacted or contain private identifiers.
function category(entry: Entry): string | null {
  if (entry.kind === 'prompt') return 'Prompt events'
  if (entry.kind !== 'tool') return null
  switch (entry.title) {
    case 'Read':
      return 'File read requests'
    case 'Skill':
      return 'Skill requests'
    case 'Grep':
    case 'Glob':
      return 'Search requests'
    case 'WebFetch':
    case 'WebSearch':
      return 'Web requests'
    default:
      return /^mcp__[\w.-]+__[\w.-]+$/.test(entry.title) ? 'MCP requests' : null
  }
}

interface EvidenceGroup {
  label: string
  sequences: number[]
  failed: number
}

export function turnEvidence(entries: readonly Entry[]): EvidenceGroup[] {
  const groups = new Map<string, EvidenceGroup>()
  for (const entry of entries) {
    const source = category(entry)
    if (!source || !Number.isSafeInteger(entry.seq) || entry.seq < 0) continue
    const label = entry.agent_id ? source + ' · subagent' : source
    const group = groups.get(label) ?? { label, sequences: [], failed: 0 }
    group.sequences.push(entry.seq)
    if (entry.status === 'failed' || entry.status === 'denied') group.failed++
    groups.set(label, group)
  }
  return [...groups.values()]
}
