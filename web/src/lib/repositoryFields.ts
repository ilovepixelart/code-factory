// Edit one line at a time. Preserve ordering, unedited literals and comments exactly.
// Complex TOML (dotted keys, multiline values) stays available in the full editor.
export interface Option {
  section: string
  group: string
  key: string
  kind: string
  description: string
  example: string
  repeated: boolean
}
interface Cell {
  line: number
  value: string
  comment: string
}
interface Block {
  name: string
  start: number
  end: number
  fields: Map<string, Cell>
}
export function title(name: string) {
  return name
    .split('_')
    .map((word, i) => {
      if (['usd', 'acp', 'pr', 'uat'].includes(word)) return word.toUpperCase()
      return i ? word : word.charAt(0).toUpperCase() + word.slice(1)
    })
    .join(' ')
}
export function inputKind(field: Option) {
  if (field.kind === 'true or false') return 'flag'
  if (field.kind.startsWith('one of ')) return 'choice'
  if (field.example.startsWith('"')) return 'text'
  if (field.example.startsWith('[') || field.example.startsWith('{')) return 'literal'
  return 'number'
}
function parseField(current: Block, trimmed: string, line: number, options: Option[]) {
  const delimiter = trimmed.indexOf('=')
  if (delimiter < 1) return false
  const key = trimmed.slice(0, delimiter).trimEnd()
  if (current.fields.has(key)) return false
  if (!options.some((o) => o.section === current.name && o.key === key)) return false
  const expression = trimmed.slice(delimiter + 1).trimStart()
  const literal = expression.startsWith('"')
    ? /^("(?:[^"\\]|\\.)*")(\s*(?:#.*)?)$/.exec(expression)
    : /^('[^']*'|\[.*\]|\{.*\}|[\w.+-]+)(\s*(?:#.*)?)$/.exec(expression)
  if (!literal?.[1]) return false
  let value = literal[1]
  if (value.startsWith('"')) {
    try {
      value = String(JSON.parse(value))
    } catch {
      return false
    }
  } else if (value.startsWith("'")) value = value.slice(1, -1)
  if (/[\n\r]/.test(value)) return false
  current.fields.set(key, { line, value, comment: literal[2] ?? '' })
  return true
}
export function readFields(text: string, options: Option[]) {
  const lines = text.split('\n')
  const blocks: Block[] = []
  for (const [line, raw] of lines.entries()) {
    const trimmed = raw.trim()
    if (!trimmed || trimmed.startsWith('#')) continue
    const heading = /^(\[{1,2})(\w+)\]{1,2}\s*(?:#.*)?$/.exec(trimmed)
    const current = blocks.at(-1)
    if (heading) {
      const name = heading[2] ?? ''
      const field = options.find((o) => o.section === name)
      if (field?.repeated !== (heading[1] === '[[')) return null
      if (current) current.end = line
      blocks.push({ name, start: line, end: lines.length, fields: new Map() })
      continue
    }
    if (!current || !parseField(current, trimmed, line, options)) return null
  }
  return blocks
}
function assignment(field: Option, value: string) {
  const kind = inputKind(field)
  const raw = kind === 'choice' || kind === 'text' ? JSON.stringify(value) : value
  return field.key + ' = ' + raw
}
export function writeField(text: string, field: Option, block: Block | undefined, value: string) {
  const lines = text ? text.split('\n') : []
  const before = block?.fields.get(field.key)
  if (!value) {
    if (!before) return text
    lines.splice(before.line, 1, ...(before.comment ? [before.comment.trim()] : []))
  } else {
    const next = assignment(field, value)
    if (before) lines[before.line] = next + before.comment
    else if (block) lines.splice(block.end, 0, next)
    else lines.push(...(text ? [''] : []), '[' + field.section + ']', next)
  }
  return lines.join('\n')
}
