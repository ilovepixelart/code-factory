<script setup lang="ts">
import { usePluginSkills } from '@/lib/pluginSkills'
import { Empty, EmptyDescription } from '@/components/ui/empty'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
import SectionCard from './SectionCard.vue'

const {
  projects,
  project,
  sources,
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
  reset,
  clearCatalog,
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
    <SectionCard
      heading="plugin-sources"
      title="Skill marketplaces"
      :count="Object.keys(sources).length"
    >
      <template #action>
        <NativeSelect
          v-if="projects.length"
          :model-value="project"
          aria-label="Project"
          :disabled="busy"
          @update:model-value="changeProject(String($event))"
        >
          <NativeSelectOption v-for="item in projects" :key="item" :value="item">{{
            item
          }}</NativeSelectOption>
        </NativeSelect>
      </template>
      <p v-if="!project && !busy && !error" class="text-sm text-muted-foreground">
        Track a project to enable skills.
      </p>
      <div v-if="project" class="grid gap-3">
        <p class="text-sm text-muted-foreground">
          Claude and Codex receive enabled instructions on every run. Use trusted sources only. Your
          model provider receives this text.
        </p>
        <div
          v-for="(item, alias) in sources"
          :key="alias"
          class="flex flex-wrap items-center gap-3 border-t py-3"
        >
          <div class="min-w-0 flex-1">
            <div class="flex flex-wrap items-center gap-2">
              <strong class="text-sm">{{ alias }}</strong
              ><Badge variant="secondary">{{ item.paths.length }} enabled</Badge
              ><code class="text-sm" :title="item.revision">{{ item.revision.slice(0, 10) }}</code>
            </div>
            <p class="mt-1 truncate text-sm text-muted-foreground">
              {{ item.source || 'Enter checkout path to reconnect' }}
            </p>
          </div>
          <Button type="button" variant="outline" size="sm" :disabled="busy" @click="browse(alias)"
            >Manage</Button
          >
          <Button
            type="button"
            variant="outline"
            size="sm"
            :disabled="busy"
            @click="browse(alias, true)"
            >Check updates</Button
          >
          <Button type="button" variant="ghost" size="sm" :disabled="busy" @click="remove(alias)"
            >Remove</Button
          >
        </div>
      </div>
    </SectionCard>
    <SectionCard
      v-if="project"
      key="connect"
      heading="plugin-connect"
      :title="installed ? 'Manage source' : 'Connect a plugin repository'"
    >
      <template #action
        ><Button
          v-if="name || source"
          type="button"
          variant="ghost"
          size="sm"
          :disabled="busy"
          @click="reset()"
          >Clear</Button
        ></template
      >
      <form class="grid items-end gap-3 md:grid-cols-[1fr_2fr_1fr_auto]" @submit.prevent="browse()">
        <label for="plugin-name" class="grid gap-2 text-sm"
          >Source name<Input
            id="plugin-name"
            :model-value="name"
            :disabled="busy"
            placeholder="team"
            required
            pattern="[a-z0-9][a-z0-9_\-]{0,63}"
            @update:model-value="name = String($event)"
            @input="clearCatalog()"
        /></label>
        <label for="plugin-source" class="grid gap-2 text-sm"
          >Checkout on board host<Input
            id="plugin-source"
            :model-value="source"
            :disabled="busy"
            required
            placeholder="/path/to/plugins"
            @update:model-value="source = String($event)"
            @input="clearCatalog()"
        /></label>
        <label for="plugin-revision" class="grid gap-2 text-sm"
          >Commit (optional)<Input
            id="plugin-revision"
            :model-value="revision"
            :disabled="busy"
            placeholder="HEAD"
            @update:model-value="revision = String($event)"
            @input="clearCatalog()"
        /></label>
        <Button type="submit" :disabled="busy">Browse skills</Button>
      </form>
      <p class="mt-2 text-sm text-muted-foreground">
        Updates compare the installed commit with local HEAD. Pull changes in the plugin checkout
        first.
      </p>
    </SectionCard>
    <output v-if="busy" aria-label="Skill request" class="text-sm">Working…</output>
    <div v-if="error" role="alert" class="text-sm text-destructive">
      {{ error }}
      <Button v-if="!project" type="button" variant="outline" @click="start()">Retry</Button>
    </div>
    <output v-if="message" aria-label="Source status" class="text-sm">{{ message }}</output>
    <SectionCard
      v-if="catalog"
      key="catalog"
      heading="plugin-catalog"
      :empty="!visible.length"
      title="Available skills"
      :count="visible.length + ' of ' + catalog.paths.length"
    >
      <template #action
        ><Button type="button" :disabled="busy || !selected.length" @click="save()"
          >Save selection ({{ selected.length }})</Button
        ></template
      >
      <template #toolbar>
        <Input
          :model-value="filter"
          type="search"
          aria-label="Search skills"
          placeholder="Search by skill or plugin"
          @update:model-value="filter = String($event)"
        />
      </template>
      <template #empty
        ><Empty><EmptyDescription>No matching skills.</EmptyDescription></Empty></template
      >
      <div v-if="visible.length" class="grid min-w-0 gap-4 lg:grid-cols-2">
        <div class="grid min-w-0 content-start gap-3">
          <div class="max-h-96 divide-y overflow-auto">
            <div v-for="path in visible" :key="path" class="flex items-center gap-3 p-3">
              <Checkbox
                :aria-label="path"
                :model-value="selected.includes(path)"
                :disabled="busy"
                @update:model-value="toggle(path)"
              />
              <div class="min-w-0 flex-1">
                <p class="truncate text-sm font-medium">{{ path.split('/').at(-2) }}</p>
                <p class="truncate text-sm text-muted-foreground" :title="path">{{ path }}</p>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                :disabled="busy"
                :aria-label="'Preview ' + path"
                @click="inspect(path)"
                >Preview</Button
              >
            </div>
          </div>
        </div>
        <div class="min-w-0 rounded-lg border p-4 text-sm">
          <template v-if="preview"
            ><p class="break-all font-medium">{{ preview.path }}</p>
            <p class="my-2 text-muted-foreground">
              {{
                dependencies
                  ? 'Plugin dependencies detected. Review before using with Claude or Codex.'
                  : 'Claude and Codex · Markdown instructions only'
              }}
            </p>
            <pre class="max-h-80 overflow-auto whitespace-pre-wrap break-words text-sm">{{
              preview.text
            }}</pre>
          </template>
          <p v-else class="text-muted-foreground">
            Preview a skill to review its instructions. Bundled tools, scripts and hooks are
            excluded.
          </p>
        </div>
      </div>
    </SectionCard>
  </div>
</template>
