<script setup lang="ts">
import { ref } from 'vue'
import { PlusSignIcon, GitBranchIcon } from '@hugeicons/core-free-icons'
import { HugeiconsIcon } from '@hugeicons/vue'
import MarketplaceRow from './MarketplaceRow.vue'
import MarketplaceDialog from './MarketplaceDialog.vue'
import ReadState from './ReadState.vue'
import { Empty, EmptyTitle, EmptyDescription, EmptyHeader, EmptyMedia } from '@/components/ui/empty'
import PluginSkillRow from './PluginSkillRow.vue'
import { usePluginSkills, type MarketplaceDraft } from '@/lib/pluginSkills'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Select, SelectItem } from '@/components/ui/select'
import SectionCard from './SectionCard.vue'

const {
  stages,
  details,
  copyFrom,
  projects,
  project,
  markets,
  active,
  loaded,
  plugin,
  plugins,
  onlySelected,
  missing,
  conflict,
  dirty,
  catalog,
  selected,
  filter,
  preview,
  error,
  message,
  busy,
  installed,
  visible,
  dependencies,
  connect,
  start,
  browse,
  inspect,
  toggle,
  save,
  remove,
  changeProject,
} = usePluginSkills()

const adding = ref(false)
function open() {
  if (busy.value) return
  error.value = ''
  adding.value = true
}
function cancel() {
  adding.value = false
  error.value = ''
}
async function register(draft: MarketplaceDraft) {
  if (!adding.value || busy.value) return
  if (await connect(draft)) adding.value = false
}
</script>

<template>
  <div class="page-wide grid min-w-0 grid-cols-1 gap-6">
    <output v-if="message" aria-label="Result" class="block text-sm">{{ message }}</output>
    <ReadState
      v-if="!loaded"
      what="skill marketplaces"
      shape="list"
      :failed="error"
      @retry="start()"
    />
    <template v-if="loaded">
      <Teleport to="#header-controls">
        <Button type="button" :disabled="busy" aria-haspopup="dialog" @click="open()">
          <HugeiconsIcon :icon="PlusSignIcon" data-icon="inline-start" aria-hidden="true" />
          Add marketplace
        </Button>
      </Teleport>
      <MarketplaceDialog
        v-if="adding"
        :busy="busy"
        :error="error"
        @connect="register($event)"
        @cancel="cancel()"
      />
      <SectionCard
        heading="plugin-sources"
        title="Skill marketplaces"
        :count="markets.length"
        :empty="!markets.length"
      >
        <template #empty>
          <Empty>
            <EmptyHeader>
              <EmptyMedia variant="icon"
                ><HugeiconsIcon :icon="GitBranchIcon" aria-hidden="true"
              /></EmptyMedia>
              <EmptyTitle>No marketplaces connected</EmptyTitle>
              <EmptyDescription
                >Connect a trusted checkout or public GitHub repository, then choose which skills to
                enable for each repository.</EmptyDescription
              >
            </EmptyHeader>
          </Empty>
        </template>
        <p v-if="markets.length" class="mb-3 text-sm text-muted-foreground">
          Connect a trusted checkout once. Choose which skills each repository sends to Claude or
          Codex.
        </p>
        <MarketplaceRow
          v-for="item in markets"
          :key="item.name + item.source"
          :item="item"
          :current="active?.name === item.name && active.source === item.source"
          :busy="busy"
          @browse="browse(item)"
          @disconnect="remove(item, true)"
        />
      </SectionCard>
      <output v-if="busy && !adding" aria-label="Progress" class="block text-sm">Working…</output>
      <div v-if="error && !adding" role="alert" class="text-sm text-destructive wrap-anywhere">
        {{ error }}
      </div>
      <div v-if="active" class="flex flex-wrap items-center gap-3 rounded-lg border p-4 text-sm">
        <strong class="wrap-anywhere">{{ active.name }}</strong>
        <div v-if="projects.length" class="flex min-w-0 max-w-full items-center gap-2">
          Repository
          <Select
            id="skill-project"
            :key="String(busy)"
            :model-value="project"
            aria-label="Repository"
            :disabled="busy"
            @update:model-value="changeProject(String($event))"
          >
            <SelectItem v-for="repo in projects" :key="repo" :value="repo"
              >{{ repo }} ({{ active.projects[repo]?.paths?.length ?? 0 }})</SelectItem
            >
          </Select>
        </div>
        <span v-else>Track a repository to enable skills.</span>
        <Badge variant="secondary">{{ installed?.paths.length ?? 0 }} enabled</Badge>
        <code v-if="catalog" :title="catalog.revision">{{ catalog.revision.slice(0, 10) }}</code>
        <Button
          class="ml-auto"
          type="button"
          size="sm"
          variant="outline"
          :disabled="busy"
          @click="browse(active, true)"
          >Check updates</Button
        >
        <Button
          v-if="installed"
          class="h-auto min-h-8 max-w-full whitespace-normal wrap-anywhere"
          type="button"
          size="sm"
          variant="ghost"
          :disabled="busy"
          @click="remove(active)"
          >Disable for {{ project }}</Button
        >
      </div>
      <p v-if="conflict" role="alert">
        This repository uses the same name for another checkout. Disable that source first.
      </p>
      <p v-if="catalog && missing.length" role="alert">
        Saving will remove skills missing at this revision: {{ missing.join(', ') }}
      </p>
      <SectionCard
        v-if="catalog"
        key="catalog"
        heading="plugin-catalog"
        :empty="!visible.length"
        title="Available skills"
        :count="visible.length + ' of ' + catalog.paths.length"
      >
        <template #action
          ><Button
            class="h-auto min-h-9 max-w-full whitespace-normal wrap-anywhere"
            type="button"
            :disabled="
              busy ||
              !project ||
              conflict ||
              !selected.length ||
              (!dirty && installed?.revision === catalog.revision)
            "
            @click="save()"
            >Save {{ selected.length }} for {{ project || 'repository' }}</Button
          ></template
        >
        <template #toolbar
          ><div class="flex flex-wrap items-center gap-2">
            <Select
              v-if="
                active && project && Object.keys(active.projects).some((repo) => repo !== project)
              "
              :key="String(busy)"
              aria-label="Copy selection from"
              :disabled="busy"
              model-value=""
              @update:model-value="copyFrom(String($event))"
            >
              <SelectItem value="">Copy selection from…</SelectItem>
              <SelectItem
                v-for="repo in Object.keys(active.projects).filter((repo) => repo !== project)"
                :key="repo"
                :value="repo"
                >{{ repo }}</SelectItem
              >
            </Select>
            <Select
              aria-label="Plugin"
              :model-value="plugin"
              @update:model-value="plugin = String($event)"
            >
              <SelectItem value="">All plugins</SelectItem>
              <SelectItem v-for="group in plugins" :key="group" :value="group">{{
                group
              }}</SelectItem>
            </Select>
            <Button
              type="button"
              size="sm"
              :variant="onlySelected ? 'secondary' : 'outline'"
              :aria-pressed="onlySelected"
              @click="onlySelected = !onlySelected"
              >Selected only ({{ selected.length }})</Button
            >

            <Input
              class="min-w-0 flex-1 basis-48"
              :model-value="filter"
              type="search"
              aria-label="Search skills"
              placeholder="Search by skill or plugin"
              @update:model-value="filter = String($event)"
            /></div
        ></template>
        <template #empty
          ><Empty><EmptyTitle>No matching skills.</EmptyTitle></Empty></template
        >
        <div v-if="visible.length" class="grid min-w-0 gap-4 lg:grid-cols-2">
          <div class="max-h-96 divide-y overflow-auto">
            <div v-for="path in visible" :key="path" class="flex items-center gap-3 p-3">
              <PluginSkillRow
                :stages="stages[path] ?? []"
                :path="path"
                :selected="selected.includes(path)"
                :busy="busy"
                :disabled="busy || !project || conflict"
                :detail="details[path]"
                :projects="active?.projects ?? {}"
                @update:stages="stages[path] = $event"
                @toggle="toggle(path)"
                @inspect="inspect(path)"
              />
            </div>
          </div>
          <div class="min-w-0 rounded-lg border p-4 text-sm">
            <template v-if="preview"
              ><p class="break-all font-medium">{{ preview.path }}</p>
              <p v-if="dependencies" class="my-2 text-muted-foreground">
                Plugin dependencies detected. Review before using with Claude or Codex.
              </p>
              <p v-else class="my-2 text-muted-foreground">
                Claude and Codex · Markdown instructions only
              </p>
              <pre class="max-h-80 overflow-auto whitespace-pre-wrap break-words text-sm">{{
                preview.text
              }}</pre>
            </template>
            <p v-else class="text-muted-foreground">
              Preview the instructions. Bundled tools, scripts and hooks are excluded.
            </p>
          </div>
        </div>
      </SectionCard>
    </template>
  </div>
</template>
