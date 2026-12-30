# Inline LTG activity for Hermes Desktop

## Purpose

Show the outcome of an LTG call in the same place as its existing chat row. The rich view should answer what happened without opening a technical log. This is a presentation change, not an MCP tool or a new way to operate the gateway.

## Delivery and compatibility

Public LTG ships the optional Hermes Desktop source integration. Stock Hermes plugins cannot replace tool rows. Apply the integration to a compatible Hermes source checkout and rebuild that client; installing or updating the LTG server alone does not change Desktop. Keep the source integration separate from the private gateway, and stop on incompatible source instead of editing an installed binary or migrating anyone’s configuration.

### Install or remove

Use a clean Hermes Agent source checkout at `v0.23.6`. From a terminal with LTG installed:

```sh
ltg hermes-activity /path/to/hermes-agent --check
ltg hermes-activity /path/to/hermes-agent
```

From the Hermes checkout, load its pinned toolchain (`source ./activate` in Bash or `. ./activate.ps1` in PowerShell). Run `pnpm install --frozen-lockfile` followed by `pnpm --dir apps/desktop start`. Keep the existing MCP binding named `ltg`. With tool activity on, Product view shows the cards; switch to Technical view in Desktop’s Appearance settings for the stock output. To remove the integration, run the same LTG command with `--revert` and rebuild. `--check` can also be combined with `--revert` to check removal without writing. The command refuses incompatible source or conflicting edits; it does not install dependencies or start Hermes.

The integration consumes existing tool arguments, result and timing from the transcript, whether live or reloaded. It matches the exact `ltg` MCP alias and the `web-search`, `web-extract` and `model-switcher` tool names (including Hermes’ underscore normalization). The public LTG package exposes these tools only when enabled. The integration does not enable them. Single deferred LTG calls and source-matched untrusted result envelopes are supported. Mixed batches, other calls and unknown result formats keep the stock renderer. The Desktop technical view retains the stock rows and raw output.

## Cards

| Call | Visible at a glance | Disclosure |
| --- | --- | --- |
| Model switcher | Host, requested model when present, call duration, and confirmed state or failure reason | Original result in the stock technical view. A pending call is not ready; readiness requires explicit result evidence. Ollama residency does not establish inference or listener health. An interrupted or missing result never implies success. |
| Web search | Query and total returned results, with the first two source rows | Remaining returned results, preserving order. A zero-result reply is distinct from an error. |
| Web extract | Page title when supplied, otherwise a source name; source and short snippet | Adjacent extract calls in the same tool group collapse into one disclosure with page count. Never group across another call or chat message. Truncation is distinguished from a complete extract. |

Use the existing tool activity setting and theme. Disclosures are keyboard-operable. Source links are explicit user navigation, never prefetched or followed automatically. Only credential-free HTTP(S) links are rendered as links. Payload text is escaped and bounded; untrusted tool or page text is not executed, and the cards do not read new data, write data, issue tool calls, retry a model operation, log payloads, or change permissions. The original result stays in its existing transcript location.

Use a black card surface in dark mode and a bordered theme surface in light mode. Neither uses shadows. Emphasize failures with a written badge and a contrasting edge; underline source links and show keyboard focus. When a search is folded, distinguish its total results from the two initially visible. Count extracts separately as pages.

## Verification

Apply the integration to a clean compatible Hermes source checkout. Exercise the actual transcript renderer with successful, pending, failed, interrupted, empty and malformed calls, mixed tool groups, and the technical fallback. Verify the public stdio web response shape against the card adapter without operating private services. Inspect the rendered cards and keyboard disclosures at chat width. Report the source version checked separately from any deployed client or published GitHub change.

For development, copy `integrations/hermes-desktop/src/*.test.*` into `apps/desktop/src/components/assistant-ui/tool/` in the patched Hermes checkout. Run `pnpm --dir apps/desktop exec vitest run --project ui ltg-activity tool-feed-chrome` there. LTG's Python suite also checks that the install command refuses conflicting sources without modifying them.

The patch includes context from Hermes Agent, distributed under its [MIT license](../ltg/hermes_activity_assets/LICENSE.hermes).
