# The code-factory landing page

From the repository root, one command rebuilds the stylesheet and serves the page live at
<http://127.0.0.1:8100>, reloading on every edit; `build` writes the static files instead:

    sh scripts/site.sh             # PORT=8101 for another port
    sh scripts/site.sh build [BASE]

To run individual steps, change into `site/` first. Build static HTML from the templates in
`web/templates` with:

    uv run python build_static.py [BASE]    # writes dist/; BASE is the path it is served under

The build fails on a local link that resolves to no file it wrote. To serve the same templates
during development, run:

    uv run uvicorn web.app:app --port 8100 --reload

The htmx example switcher only ever does a GET for HTML, which a file on disk answers as well as a
route, so it works in both renders.

Every snippet the page shows is in `web/snippets.toml`;
`tests/integration/site/test_site_snippets.py` holds each one to the board: an MCP call to the tool
listings in `tests/support/golden/mcp/`, a command line to the `code-factory` parser, a config to
the rules of `code-factory config check`. Offline builds use the version in the project's `pyproject.toml`.
Pages uses the most recently published GitHub release, including prereleases. For the same
metadata locally, run `export SITE_RELEASE="$(sh site/release.sh)"` from the repository root
before starting the preview or build. This requires gh and jq.

The stylesheet is built with Tailwind's CLI, at the version the web app uses, and committed:

    pnpm dlx @tailwindcss/cli@4.3.3 -i styles/input.css -o web/static/app.css --minify

`tests/unit/site/test_site_css.py` fails when the markup uses a utility the committed file lacks,
which is what a forgotten rebuild looks like. The theme tokens are the web app's
(`web/src/styles/app.css`); copy a change there into `styles/input.css`.

The landing page describes the local board and shows tested command examples. Start the sample
board with `sh scripts/demo.sh` from the repository root to try its interface.

[GitHub Pages](https://ilovepixelart.github.io/code-factory/) deploys the static build when
the landing page or project version changes on `main`, or a release is published, edited,
unpublished or deleted. Release events dispatch the Pages workflow on `main` because the
deployment environment only accepts that branch. The build reads the current releases,
uses the committed stylesheet and applies the base path GitHub Pages reports.

To retry a failed refresh, run `gh workflow run pages.yml --ref main` and check the
published version on the landing page.

Repository stars, non-bot contributor count and the most recent default branch
commit date are build-time snapshots from `release.sh`. Missing stats are omitted. The test count
is a rounded floor verified by the site integration tests.

## GitHub branding

The README banner and social preview share the fonts, mark and board image in
[brand.html](brand.html). With the web project's Playwright dependencies and Chromium installed,
run `node site/render-brand.cjs` from the repository root. It writes the README banner to
`docs/assets/code-factory.png` and the 1200 × 630 social card to `site/web/static/preview.png`.
The landing page uses the latter for Open Graph. GitHub's repository social preview is a
separate upload.

### Suggested repository profile

> From coding agents to a software factory. Coordinate Claude Code and Codex across repositories on one self-hosted board with automatic repairs, shared memory and merge approvals.

Keep the project URL at <https://ilovepixelart.github.io/code-factory/>. Add
`agent-orchestration`, `multi-repo` and `software-delivery` alongside the existing topics.
