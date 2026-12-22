import { GithubIcon, GitlabIcon, MicrosoftIcon } from '@hugeicons/core-free-icons'
import { ask } from './actions'
export const hosts = { github: 'GitHub', gitlab: 'GitLab', azure: 'Azure DevOps (VSTS)' }
export const providerIcons = { github: GithubIcon, gitlab: GitlabIcon, azure: MicrosoftIcon }
export type Host = keyof typeof hosts
export interface Provider {
  id: string
  host: Host
  namespace: string
  token_set: boolean
  revision: string
  repository_count: number
  cleanup_pending?: boolean
}

export function linkedCount(count: number) {
  return count === 1 ? '1 linked repository' : `${String(count)} linked repositories`
}

export const gitProviders = '/api/git-providers'

function isCatalogUrl(value: unknown): value is string {
  if (typeof value !== 'string' || !value.startsWith('https://')) return false
  try {
    const url = new URL(value)
    return (
      !url.username &&
      !url.password &&
      !url.search &&
      !url.hash &&
      decodeURIComponent(url.pathname).length > 1
    )
  } catch {
    return false
  }
}

export async function catalog(id: string, signal: AbortSignal): Promise<string[]> {
  const response = await ask<unknown>(
    gitProviders + '/' + encodeURIComponent(id) + '/repositories',
    signal,
  )
  if (!Array.isArray(response) || !response.every(isCatalogUrl))
    throw new TypeError('Invalid repository catalog')
  return response
}
