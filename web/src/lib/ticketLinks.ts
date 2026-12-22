export type LinkKind = 'parent' | 'child' | 'blocked_by' | 'blocks'

export const LINK_KINDS: [LinkKind, string][] = [
  ['parent', 'Parent'],
  ['child', 'Child'],
  ['blocked_by', 'Blocked by'],
  ['blocks', 'Blocks'],
]

/** Describe the resulting relationship with the labels visible when the user acted. */
export function linkNotice(kind: LinkKind, ticket: string, target: string, added: boolean): string {
  const [left, right] = kind === 'parent' || kind === 'blocks' ? [target, ticket] : [ticket, target]
  const relation = kind === 'parent' || kind === 'child' ? 'the parent of' : 'blocked by'
  return `${left} is ${added ? '' : 'no longer '}${relation} ${right}`
}
