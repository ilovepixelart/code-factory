import { GithubIcon, GitlabIcon, MicrosoftIcon } from '@hugeicons/core-free-icons'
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
