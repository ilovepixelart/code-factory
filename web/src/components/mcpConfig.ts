export interface Settings {
  name: string
  enabled: boolean
  timeout_seconds: number
}
export interface Connection extends Settings {
  url: string
  id: string
  credential: string
}
export const base = '/api/integrations/mcp'
export type Draft = Settings & { url: string }
export function parseConfig(text: string): Draft {
  const obj: unknown = JSON.parse(text)
  if (!obj || typeof obj !== 'object' || Array.isArray(obj)) throw new Error('Use a server object.')
  const record = obj as Record<string, unknown>
  const { name, url, enabled = true, timeout_seconds = 25 } = record
  if (Object.keys(record).some((k) => !['name', 'url', 'enabled', 'timeout_seconds'].includes(k)))
    throw new Error(
      'Use only name, url, enabled and timeout_seconds. Keep secrets on the Factory host.',
    )
  if (typeof name !== 'string' || !name.trim() || name.trim().length > 64)
    throw new Error('Enter a name of up to 64 characters.')
  if (
    typeof enabled !== 'boolean' ||
    typeof timeout_seconds !== 'number' ||
    !Number.isInteger(timeout_seconds) ||
    timeout_seconds < 1 ||
    timeout_seconds > 120
  )
    throw new Error('Use a boolean for enabled and a timeout of 1–120 seconds.')
  return { name: name.trim(), url: parseAddress(url), enabled, timeout_seconds }
}

function parseAddress(url: unknown) {
  if (typeof url !== 'string' || !url.trim() || url.length > 512)
    throw new Error('Enter the server URL or image ID.')
  const address = url.trim()
  if (!/^docker:\/\/sha256:[a-f0-9]{64}$/.test(address) && !/^https:\/\/[^\s@?#]+$/.test(address))
    throw new Error(
      'Use public HTTPS without credentials or query parameters, or a full Docker image ID.',
    )
  return address
}
