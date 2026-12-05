# game-workflows

Reusable GitHub Actions workflows (`on: workflow_call`) shared by the game repositories,
in the way [arcade-deploy](https://github.com/Stephenson-Software/arcade-deploy) shares the deploy step.
Each caller keeps its own triggers, `concurrency` and `permissions`, decides whether a run deploys,
and passes `ARCADE_TOKEN` explicitly. Pin callers to `@v1`.

| Workflow | For | Jobs |
| --- | --- | --- |
| `static-game.yml` | static HTML/JS games (tangle, inkling, tapeworks, casework, coastline, second-helping, forward-two, frozen-star) | test (+ smoke, artifact), Deploy to the arcade |
| `static-game-release.yml` | static games' release downloads (coastline, second-helping) | Build and release (dry run without a tag) |
| `tak-game-test.yml` | Python games on tak (Tidewater, Overwinter) | test (Python matrix), docker |
| `tak-game-arcade.yml` | Python games on tak | deploy |
| `cpp-game-ci.yml` | C++ Strata games (atman, familiar, kindling, sisyphus) | Rules and tests (Linux / Windows), Game (Linux headless), Game (Windows, MSVC) |
| `strata-bump.yml` | Strata games (weekly schedule in each caller) | Bump Strata to its latest release (opens a PR) |
| `cpp-game-web.yml` | C++ Strata games' browser builds | Web build and smoke test (headless Chromium) + arcade deploy |

Every workflow takes an `extra-check` script input (for example `tools/check-strata-web.sh`), run
early in the main job, so a repo can add a check without forking the workflow.

## Strata bump

`strata-bump.yml` finds the latest Strata release, runs `web/strata-kit/update.sh <tag>` where the
web kit is vendored, moves the `<PREFIX>_STRATA_REF` CMake default and any ref files, and opens a
pull request. A PR opened with `GITHUB_TOKEN` does not trigger `pull_request` workflows, so the
workflows named in `ci-workflows` are started on the bump branch with workflow_dispatch (never one
that mentions `ARCADE_TOKEN`: a dispatched run deploys). With a `BUMP_TOKEN` secret every PR
workflow runs normally. Auto-merge is set only where the base branch requires status checks.

## Check names

Check runs from a called workflow are named `<caller job> / <job>`. Anything that waits for a check
by name (quartermaster's `requiredChecks`, branch protection) must use the new names.

## Deploy conditions

Callers compute the deploy flag and pass it in, so the conditions stay visible in each repo:

```yaml
deploy: ${{ github.event_name == 'workflow_dispatch' || (github.event_name == 'push' && vars.ARCADE_ENABLED == 'true') }}
secrets:
  ARCADE_TOKEN: ${{ secrets.ARCADE_TOKEN }}
```

## Example

```yaml
name: CI
on:
  pull_request:
  push:
    branches: [main]
  workflow_dispatch:
permissions:
  contents: read
concurrency:
  group: ci-${{ github.ref }}
  cancel-in-progress: true
jobs:
  ci:
    uses: Preponderous-Software/game-workflows/.github/workflows/static-game.yml@v1
    with:
      slug: coastline
      node-version: "20"
      test: node tests/fractal.test.cjs
      playwright: 1.61.1
      smoke: node tests/play.cjs smoke-out
      artifact-name: playthrough
      deploy: ${{ github.event_name == 'workflow_dispatch' || (github.event_name == 'push' && vars.ARCADE_ENABLED == 'true') }}
    secrets:
      ARCADE_TOKEN: ${{ secrets.ARCADE_TOKEN }}
```

Check names in callers become `<caller job> / <job>` (for example `ci / Deploy to the arcade`).

## Versioning

`v1` moves forward with backwards-compatible changes; a breaking input change gets `v2`.

## License

MIT
