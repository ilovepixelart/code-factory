import { GithubIcon, GitlabIcon, MicrosoftIcon } from '@hugeicons/core-free-icons'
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
