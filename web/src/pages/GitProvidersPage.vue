<script setup lang="ts">
import { computed, ref, useTemplateRef } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { HugeiconsIcon } from '@hugeicons/vue'
import { ArrowRight01Icon, GitBranchIcon, PlusSignIcon } from '@hugeicons/core-free-icons'
import ContentCard from '@/components/ContentCard.vue'
import SectionCard from '@/components/SectionCard.vue'
import GitProviderDialog from '@/components/GitProviderDialog.vue'
import ProviderAccess from '@/components/ProviderAccess.vue'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import EditDialogButton from '@/components/EditDialogButton.vue'
import ReadState from '@/components/ReadState.vue'
import StaleReadNotice from '@/components/StaleReadNotice.vue'
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemTitle,
} from '@/components/ui/item'
import { ask } from '@/lib/actions'
import { editBlock, readAgain } from '@/lib/queries'
import { hosts, providerIcons, gitProviders, type Provider } from '@/lib/gitProviders'

const editor = useTemplateRef<InstanceType<typeof GitProviderDialog>>('editor')
const saved = ref<{ id: string; namespace: string }>()
const cleanupPending = ref(false)
const client = useQueryClient()
const queryKey = ['git-providers']
const list = useQuery({
  queryKey,
  queryFn: ({ signal }) => ask<Provider[]>(gitProviders, signal),
})

const failed = computed(() => (list.isError.value ? 'Unable to load providers.' : ''))
const blocked = computed(() => editBlock(list.isFetching.value, failed.value))

// A one-time handoff. A shared /repositories link should never contact a provider.
function addFrom(id: string) {
  return { path: '/repositories', state: { addFromProvider: id } }
}

function onSaved(result: Provider) {
  const { id, host, namespace, token_set, revision, repository_count } = result
  cleanupPending.value = result.cleanup_pending === true
  client.removeQueries({ queryKey: ['provider-repositories', id] })
  client.removeQueries({ queryKey: ['provider-access', id] })
  saved.value = { id, namespace }
  // Cancel older reads before updating the last known list. A single save is not a
  // complete first read. Keep only the public fields from the confirmed response.
  void readAgain(client, queryKey, list)
  const confirmed = { id, host, namespace, token_set, revision, repository_count }
  client.setQueryData<Provider[]>(queryKey, (rows) => {
    if (!rows) return
    if (!rows.some((item) => item.id === id)) return [...rows, confirmed]
    return rows.map((item) => (item.id === id ? confirmed : item))
  })
}
</script>
<template>
  <Teleport to="#header-controls">
    <Button
      type="button"
      aria-haspopup="dialog"
      :disabled="editor?.busy"
      @click="editor?.open($event)"
    >
      <HugeiconsIcon :icon="PlusSignIcon" data-icon="inline-start" aria-hidden="true" />
      Add provider
    </Button>
  </Teleport>
  <ReadState
    v-if="!list.data.value"
    restartable
    what="Git providers"
    shape="list"
    :failed="failed"
    @retry="void readAgain(client, queryKey, list)"
  />
  <div class="page-wide grid min-w-0 grid-cols-1 gap-6 empty:hidden">
    <StaleReadNotice v-if="list.data.value" :reason="failed" @retry="list.refetch()" />
    <SectionCard
      v-if="list.data.value"
      title="Configured providers"
      heading="configured-git-providers"
      :count="list.data.value.length"
      :empty="!failed && list.data.value.length === 0"
    >
      <template #action>
        <RouterLink
          class="inline-flex items-center gap-1 text-sm font-medium hover:underline"
          to="/repositories"
        >
          Repositories
          <HugeiconsIcon :icon="ArrowRight01Icon" class="size-4" aria-hidden="true" />
        </RouterLink>
      </template>
      <template #empty>
        <Empty>
          <EmptyHeader>
            <EmptyMedia variant="icon"
              ><HugeiconsIcon :icon="GitBranchIcon" aria-hidden="true"
            /></EmptyMedia>
            <EmptyTitle>No Git providers yet</EmptyTitle>
            <EmptyDescription
              >Use Add provider to connect GitHub, GitLab or Azure DevOps and browse
              repositories.</EmptyDescription
            >
          </EmptyHeader>
        </Empty>
      </template>
      <ItemGroup v-if="list.data.value.length" aria-label="Git providers" class="gap-3">
        <ContentCard v-for="item in list.data.value" :key="item.id" role="listitem">
          <Item>
            <ItemMedia variant="icon" class="size-10 rounded-lg bg-muted">
              <HugeiconsIcon :icon="providerIcons[item.host]" aria-hidden="true" />
            </ItemMedia>
            <ItemContent class="min-w-0 basis-48">
              <ItemTitle class="max-w-full line-clamp-none wrap-anywhere">{{
                item.namespace
              }}</ItemTitle>
              <ItemDescription class="line-clamp-none wrap-anywhere"
                >{{ hosts[item.host] }} ·
                {{ item.token_set ? 'Personal access token' : 'Public access' }}</ItemDescription
              >
            </ItemContent>
            <ItemActions class="flex-wrap">
              <EditDialogButton
                :blocked="blocked"
                variant="secondary"
                size="sm"
                :disabled="editor?.busy"
                @edit="editor?.open($event, item)"
              >
                Edit <span class="sr-only">{{ hosts[item.host] }} {{ item.namespace }}</span>
              </EditDialogButton>
              <Button as-child variant="outline" size="sm">
                <RouterLink :to="addFrom(item.id)" aria-haspopup="dialog">
                  <HugeiconsIcon :icon="PlusSignIcon" data-icon="inline-start" aria-hidden="true" />
                  Add repository<span class="sr-only">
                    from {{ hosts[item.host] }} {{ item.namespace }}</span
                  >
                </RouterLink>
              </Button>
            </ItemActions>
            <ProviderAccess :provider="item" :disabled="!!blocked || !!editor?.busy" />
          </Item>
        </ContentCard>
      </ItemGroup>
    </SectionCard>
    <p v-if="saved" aria-live="polite" class="rounded-md bg-muted p-3 text-sm wrap-anywhere">
      {{ saved.namespace }} saved.
      <RouterLink
        :to="addFrom(saved.id)"
        aria-haspopup="dialog"
        class="font-medium underline underline-offset-4"
        >Choose a repository</RouterLink
      >
    </p>
    <Alert v-if="saved && cleanupPending">
      <AlertTitle>Check your local credential store</AlertTitle>
      <AlertDescription>
        Factory saved the new token but couldn’t confirm removal of the previous token. Check
        whether the previous token is still in use before revoking it with your provider.
      </AlertDescription>
    </Alert>
    <GitProviderDialog
      ref="editor"
      @opened="saved = undefined"
      @saved="onSaved($event)"
      @conflict="list.refetch()"
    />
  </div>
</template>
