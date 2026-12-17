<script setup lang="ts">
import { Empty, EmptyTitle } from '@/components/ui/empty'
import PluginSkillRow from './PluginSkillRow.vue'
import { usePluginSkills } from '@/lib/pluginSkills'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
import SectionCard from './SectionCard.vue'

const {
  stages,
  details,
  copyFrom,
  projects,
  project,
  markets,
  active,
  adding,
  plugin,
  plugins,
  onlySelected,
  missing,
  conflict,
  dirty,
  name,
  source,
  revision,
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
</script>

<template>
  <div class="page-wide grid min-w-0 grid-cols-1 gap-6">
    <SectionCard heading="plugin-sources" title="Skill marketplaces" :count="markets.length">
      <template #action>
        <Button
          v-if="markets.length"
          type="button"
          variant="outline"
          :disabled="busy"
          @click="adding = !adding"
          >{{ adding ? 'Cancel' : 'Add marketplace' }}</Button
        >
      </template>
      <p class="mb-3 text-sm text-muted-foreground">
        Connect a trusted checkout once. Choose which skills each project sends to Claude or Codex.
      </p>
      <div
        v-for="item in markets"
        :key="item.name + item.source"
        class="flex flex-wrap items-center gap-3 border-t py-3"
      >
        <div class="min-w-0 flex-1 basis-56">
          <div class="flex flex-wrap items-center gap-2">
            <strong>{{ item.name }}</strong>
            <Badge variant="secondary">{{ Object.keys(item.projects).length }} projects</Badge>
          </div>
          <p class="mt-1 truncate text-sm text-muted-foreground" :title="item.source">
            {{ item.source || 'Checkout unavailable' }}
          </p>
          <p v-if="Object.keys(item.projects).length" class="mt-1 text-sm">
            {{ Object.keys(item.projects).join(' · ') }}
          </p>
        </div>
        <Button type="button" size="sm" :disabled="busy" @click="browse(item)"
          >Browse skills</Button
        >
        <Button
          v-if="!Object.keys(item.projects).length"
          type="button"
          size="sm"
          variant="ghost"
          :disabled="busy"
          @click="remove(item, true)"
          >Disconnect</Button
        >
      </div>
    </SectionCard>
    <SectionCard
      v-if="adding"
      key="connect"
      heading="plugin-connect"
      title="Connect a plugin repository"
    >
      <form
        class="grid items-end gap-3 md:grid-cols-[1fr_2fr_1fr_auto]"
        @submit.prevent="connect()"
      >
        <label for="plugin-name" class="grid gap-2 text-sm"
          >Source name<Input
            id="plugin-name"
            :model-value="name"
            :disabled="busy"
            placeholder="team"
            required
            pattern="[a-z0-9][a-z0-9_\-]{0,63}"
            @update:model-value="name = String($event)"
        /></label>
        <label for="plugin-source" class="grid gap-2 text-sm"
          >Checkout path or public GitHub URL<Input
            id="plugin-source"
            :model-value="source"
            :disabled="busy"
            required
            placeholder="https://github.com/owner/repo"
            @update:model-value="source = String($event)"
        /></label>
        <label for="plugin-revision" class="grid gap-2 text-sm"
          >Commit (optional)<Input
            id="plugin-revision"
            :model-value="revision"
            :disabled="busy"
            placeholder="HEAD"
            @update:model-value="revision = String($event)"
        /></label>
        <Button type="submit" :disabled="busy">Connect marketplace</Button>
      </form>
      <p class="mt-2 text-sm text-muted-foreground">
        For private sources, use a local checkout with skills/&lt;name&gt;/SKILL.md. Pull changes
        before checking for updates. Only committed Markdown is imported.
      </p>
    </SectionCard>
    <output v-if="busy" aria-label="Progress" class="block text-sm">Working…</output>
    <div v-if="error" role="alert" class="text-sm text-destructive">
      {{ error }}
      <Button v-if="!markets.length" type="button" variant="outline" @click="start()">Retry</Button>
    </div>
    <output v-if="message" aria-label="Result" class="block text-sm">{{ message }}</output>
    <div v-if="active" class="flex flex-wrap items-center gap-3 rounded-lg border p-4 text-sm">
      <strong>{{ active.name }}</strong>
      <div v-if="projects.length" class="flex items-center gap-2">
        Project
        <NativeSelect
          id="skill-project"
          :key="String(busy)"
          :model-value="project"
          aria-label="Project"
          :disabled="busy"
          @update:model-value="changeProject(String($event))"
        >
          <NativeSelectOption v-for="repo in projects" :key="repo" :value="repo"
            >{{ repo }} ({{ active.projects[repo]?.paths?.length ?? 0 }})</NativeSelectOption
          >
        </NativeSelect>
      </div>
      <span v-else>Track a project to enable skills.</span>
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
        type="button"
        size="sm"
        variant="ghost"
        :disabled="busy"
        @click="remove(active)"
        >Disable for {{ project }}</Button
      >
    </div>
    <p v-if="conflict" role="alert">
      This project uses the same name for another checkout. Disable that source first.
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
          type="button"
          :disabled="
            busy ||
            !project ||
            conflict ||
            !selected.length ||
            (!dirty && installed?.revision === catalog.revision)
          "
          @click="save()"
          >Save {{ selected.length }} for {{ project || 'project' }}</Button
        ></template
      >
      <template #toolbar
        ><div class="flex flex-wrap items-center gap-2">
          <NativeSelect
            v-if="
              active && project && Object.keys(active.projects).some((repo) => repo !== project)
            "
            :key="String(busy)"
            aria-label="Copy selection from"
            :disabled="busy"
            model-value=""
            @update:model-value="copyFrom(String($event))"
          >
            <NativeSelectOption value="">Copy selection from…</NativeSelectOption>
            <NativeSelectOption
              v-for="repo in Object.keys(active.projects).filter((repo) => repo !== project)"
              :key="repo"
              :value="repo"
              >{{ repo }}</NativeSelectOption
            >
          </NativeSelect>
          <NativeSelect
            aria-label="Plugin"
            :model-value="plugin"
            @update:model-value="plugin = String($event)"
          >
            <NativeSelectOption value="">All plugins</NativeSelectOption>
            <NativeSelectOption v-for="group in plugins" :key="group" :value="group">{{
              group
            }}</NativeSelectOption>
          </NativeSelect>
          <Button
            type="button"
            size="sm"
            :variant="onlySelected ? 'secondary' : 'outline'"
            :aria-pressed="onlySelected"
            @click="onlySelected = !onlySelected"
            >Selected only ({{ selected.length }})</Button
          >

          <Input
            class="min-w-0 flex-1"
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
  </div>
</template>
