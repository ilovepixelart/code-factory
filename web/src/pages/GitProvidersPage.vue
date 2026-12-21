<script setup lang="ts">
import { ref, useTemplateRef } from 'vue'
import { useQuery, useQueryClient } from '@tanstack/vue-query'
import { HugeiconsIcon } from '@hugeicons/vue'
import { ArrowRight01Icon, GitBranchIcon, PlusSignIcon } from '@hugeicons/core-free-icons'
import ContentCard from '@/components/ContentCard.vue'
import SectionCard from '@/components/SectionCard.vue'
import GitProviderDialog from '@/components/GitProviderDialog.vue'
import { Button } from '@/components/ui/button'
import { Empty, EmptyDescription, EmptyHeader, EmptyMedia, EmptyTitle } from '@/components/ui/empty'
import { FieldError } from '@/components/ui/field'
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
import { readAgain } from '@/lib/queries'
import { hosts, providerIcons, gitProviders, type Provider } from '@/lib/gitProviders'

const editor = useTemplateRef<InstanceType<typeof GitProviderDialog>>('editor')
const saved = ref('')
const client = useQueryClient()
const queryKey = ['git-providers']
const list = useQuery({
  queryKey,
  queryFn: ({ signal }) => ask<Provider[]>(gitProviders, signal),
})

function onSaved(result: Provider) {
  client.removeQueries({ queryKey: ['provider-repositories', result.id] })
  saved.value = result.namespace
  void readAgain(client, queryKey, list)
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
  <div class="page-wide grid min-w-0 grid-cols-1 gap-6">
    <SectionCard
      title="Configured providers"
      heading="configured-git-providers"
      :count="list.data.value?.length ?? null"
      :empty="!list.isError.value && list.data.value?.length === 0"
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
      <div v-if="list.isError.value" class="flex flex-wrap items-center gap-3">
        <FieldError>Unable to load providers.</FieldError>
        <Button
          type="button"
          variant="outline"
          size="sm"
          :disabled="list.isFetching.value"
          @click="list.refetch()"
          >Try again</Button
        >
      </div>
      <output
        v-else-if="list.isPending.value"
        aria-label="Provider list"
        class="text-sm text-muted-foreground"
        >Loading providers…</output
      >
      <ItemGroup v-else-if="list.data.value?.length" aria-label="Git providers" class="gap-3">
        <ContentCard v-for="item in list.data.value" :key="item.id" role="listitem">
          <Item>
            <ItemMedia variant="icon" class="size-10 rounded-lg bg-muted">
              <HugeiconsIcon :icon="providerIcons[item.host]" aria-hidden="true" />
            </ItemMedia>
            <ItemContent class="min-w-0">
              <ItemTitle class="max-w-full line-clamp-none wrap-anywhere">{{
                item.namespace
              }}</ItemTitle>
              <ItemDescription class="line-clamp-none wrap-anywhere"
                >{{ hosts[item.host] }} ·
                {{ item.token_set ? 'Personal access token' : 'Public access' }}</ItemDescription
              >
            </ItemContent>
            <ItemActions>
              <Button
                type="button"
                variant="secondary"
                size="sm"
                :disabled="editor?.busy"
                aria-haspopup="dialog"
                @click="editor?.open($event, item)"
              >
                Edit <span class="sr-only">{{ hosts[item.host] }} {{ item.namespace }}</span>
              </Button>
            </ItemActions>
          </Item>
        </ContentCard>
      </ItemGroup>
      <p v-if="saved" aria-live="polite" class="mt-3 rounded-md bg-muted p-3 text-sm wrap-anywhere">
        {{ saved }} saved.
        <RouterLink to="/repositories" class="font-medium underline underline-offset-4"
          >Choose a repository</RouterLink
        >
      </p>
      <GitProviderDialog ref="editor" @opened="saved = ''" @saved="onSaved($event)" />
    </SectionCard>
  </div>
</template>
