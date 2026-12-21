<script setup lang="ts">
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible'
import { Button } from '@/components/ui/button'
</script>
<template>
  <Collapsible>
    <CollapsibleTrigger as-child
      ><Button type="button" variant="outline">Manual API token setup</Button></CollapsibleTrigger
    >
    <CollapsibleContent>
      <ol class="mt-3 grid list-decimal gap-3 pl-5 wrap-anywhere">
        <li>Enable API token access for Atlassian MCP and save your Jira site URL above.</li>
        <li>
          For a personal token, set <code>CODE_FACTORY_ATLASSIAN_EMAIL</code> to your account email.
          Leave it unset for a service account.
        </li>
        <li>
          Optionally set <code>CODE_FACTORY_ATLASSIAN_REPOSITORY</code> to one trusted repository
          name. Leave it unset for owner-only access.
        </li>
        <li>
          Run this on the Factory host and enter the token at the prompt.
          <pre class="mt-2 rounded-md bg-muted p-3 font-mono text-xs whitespace-pre-wrap">
uv run code-factory secret set ATLASSIAN_MCP_TOKEN</pre>
        </li>
        <li>Restart the board, reload this page and test the connection.</li>
      </ol>
    </CollapsibleContent></Collapsible
  >
</template>
