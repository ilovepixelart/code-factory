import { GithubIcon, GitlabIcon, MicrosoftIcon } from '@hugeicons/core-free-icons'
import { readJson } from './actions'
export const hosts = { github: 'GitHub', gitlab: 'GitLab', azure: 'Azure DevOps (VSTS)' }
export const providerIcons = { github: GithubIcon, gitlab: GitlabIcon, azure: MicrosoftIcon }
export type Host = keyof typeof hosts
export interface Provider {
  id: string
  host: Host
  namespace: string
  token_set: boolean
}
export const gitProviders = '/api/git-providers'
export async function repositoryNames(): Promise<string[]> {
  const listed = await readJson<string[]>('/api/projects').catch(() => null)
  if (Array.isArray(listed)) return listed
  const legacy = await readJson<string[]>('/api/repositories').catch(() => null)
  return Array.isArray(legacy) ? legacy : []
}
