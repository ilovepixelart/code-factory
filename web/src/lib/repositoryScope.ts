import { ref } from 'vue'
import type { Router } from 'vue-router'
import { loadText, saveText } from './storage'

const key = 'codeFactoryRepository'
export const repositoryScope = ref(loadText(key) ?? '')
export const scopesRepository = (path: string) =>
  path === '/tickets' || path === '/tickets/list' || path === '/memory'

// An explicit address wins. Entering a scoped view inherits the browser preference.
// Removing the filter within that view means "All repositories".
export function installRepositoryScope(router: Router): void {
  router.beforeEach((to, from) => {
    if (
      scopesRepository(to.path) &&
      to.path !== from.path &&
      !('repository' in to.query) &&
      repositoryScope.value
    ) {
      return {
        path: to.path,
        query: { ...to.query, repository: repositoryScope.value },
        hash: to.hash,
      }
    }
    return true
  })
  router.afterEach((to, _from, failure) => {
    if (failure || !scopesRepository(to.path)) return
    const name = to.query.repository
    if (Array.isArray(name)) return
    repositoryScope.value = name ?? ''
    saveText(key, repositoryScope.value)
  })
}
