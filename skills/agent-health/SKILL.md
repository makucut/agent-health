---
name: agent-health
description: Manage public and private role skills, prepare new roles, plan preset handoffs and distinguish temporary runtime switches from lasting configuration changes.
---

# Agent Health

Use `ah --version` and `ah skills --help`. These instructions target the public 0.2.2 CLI on macOS/Linux. Installing the skill alone does not install the CLI. For wheel installation use the [README](https://github.com/makucut/agent-health#readme).

## CLI distribution

The PyPI distribution is `makucut-agent-health`. Try `uvx --from makucut-agent-health ah --version` or install on a clean workstation with `uv tool install makucut-agent-health`. Check `uv tool list` and `command -v ah` before changing existing installations. Upgrade that PyPI tool with `uv tool upgrade makucut-agent-health`. The original GitHub wheel and custom launchers can own the same commands. Preserve them until migration is intentional. Skill updates are separate.

## First use

1. Determine whether the user wants a temporary demo, an existing team, or a new team. Use the [two-repository walkthrough](https://github.com/makucut/agent-health/blob/main/docs/team-setup.md) for exact commands. Never depend on the maintainer's private repositories.
2. For a new team, confirm the owner and names before creating two private repositories. Keep roles and the index in one, private skill files in the other. Check remote visibility before pushing. Ignore nested source checkouts and generated links. Keep credentials, live routes, databases and session records outside Git.
3. Use an absolute trusted ROOT. Map each role to its own relative directory in `index/roles.json`. In `index/skill-sources.json` set schema 1, sources (relative root and public/private visibility), private_source, revisions, collections and links. Initialize each Git alias in revisions before sync. Visibility labels do not grant access.
4. For an existing team, clone both repositories and any public sources, then check out the commits recorded in revisions. Never overwrite local edits. Do not initialize an AO database to resolve a skill error.

## New role or existing role

Check the role index, actual directory, current session and unfinished work
first. Reuse a verified existing session for normal tasks. A missing link,
stale skill, timeout or quota error does not justify a replacement.

For a genuinely new role, create the directory and its instructions, add its
relative path to index/roles.json and prepare the source checkouts. Use skills
link for existing skills or create for a new private skill. Check assignments
with skills list and verify the resulting links. Start the client separately
in that directory using the chosen model and verify its readiness. If using AO,
follow its [Manager guide](https://github.com/makucut/agent-ops/blob/main/skills/agent-ops/manager.md)
to check the declaration and binding before dispatch. AH alone never starts,
registers or contacts a worker.

## Day-to-day commands

Use `--workspace ROOT` or a local `~/.config/agent-health/skills-workspace.json` with absolute workspace, index and sources paths. An explicit workspace bypasses that profile. Preview writes with `--dry-run`.

- `ah skills list --role ROLE --workspace ROOT` reads assignments. `ah skills --role ROLE` performs inventory and may query AO. Neither proves runtime use.
- `ah skills create NAME --role ROLE --workspace ROOT` writes a private template and registers a link. Complete the source SKILL.md.
- `ah skills link NAME --source ALIAS/path/NAME --role ROLE --workspace ROOT` links an existing source. Specify the alias for ambiguous names. Prepare public sources first.
- `ah skills rm NAME --role ROLE --workspace ROOT` detaches only the selected reference and matching symlink. Preserve the source, other roles and conflicting local files.
- Commit and push reviewed skill changes first. `ah skills sync --source ALIAS --workspace ROOT` records local Git HEAD. It does not fetch, commit or push. Review and commit the updated index separately.
- `ah skills restore --workspace ROOT` requires an explicit root. It adds missing links from prepared files. Use `--check` to validate links and report conflicts. Verify Git revisions separately.

Report what changed, unresolved sources and whether a fresh restore passed. Keep user-global skills untouched. Role links do not declare an AO role or authorize task operations.

### Manager update checklist

Resolve the alias through the configured profile or workspace index first.
An official repository may be pinned too. Public aliases absent from revisions
use update. A private or pinned Git alias uses sync and must already have a
revisions entry. Do not delete pins to force an update. For example, use
makucut/agent-health or makucut/agent-ops as the public Git source only when
that source matches the alias. Installing the wheel does not install this skill.

For private edits, change one file in the shared source repository. Commit
and push that change, sync its reviewed HEAD on the index-owning workspace
and commit the index separately. On each receiving machine obtain that index
and check out its exact source revisions before restoring links. Never sync
a stale receiving machine's HEAD back into the shared index. Resolve dirty
files and checksum conflicts at the source before proceeding.

Keep one source per skill and let AH maintain role symlinks. Never copy a
release into individual role folders or a global skills directory.

- Check `ah skills update --help` first. If missing, report the installed
  version and upgrade AH separately before attempting public updates.
- Read `index/skill-sources.json`. For private or Git-pinned sources, review
  the intended checkout and preview `ah skills sync --source ALIAS --workspace ROOT --dry-run`.
  Remove `--dry-run` to record that commit. Restore missing links, then run
  `ah skills restore --workspace ROOT --check`. Do not use npx on these sources.
- For an unpinned public source, use the steps below. For a configured local
  profile with a separate index, omit `--workspace ROOT` on update and sync.
  Repeat the update preview after applying. Expect zero changes for the same
  revision. Report skipped roles separately and inspect their links. Restore
  requires a source workspace with its own index. Verify client reload separately.

### Public releases

For a dedicated public alias without Git pins, preview
`ah skills update --source ALIAS --from OWNER/REPO --workspace ROOT --dry-run`.
Review the names, skipped destinations and content revision. Repeat without
`--dry-run` to update mapped roles via one isolated npx fetch per workstation.
Use an absolute reviewed checkout instead of OWNER/REPO to freeze the input.
Check restore on the source workspace. This does not upgrade a CLI or private skills.

### Role model presets and quota snapshots

Choose the scope before changing anything.

- Save a lasting default with presets set. For a planned migration between
  responsive sessions use the handoff below. Capture the old settings before
  saving, including fallbacks. Supply the complete desired fallback list to set.
- For a temporary shortage leave AH presets untouched. Check for unfinished
  previous work and uncertain side effects. A manager or human can wait,
  finish manually or explicitly choose an available model. When using AO on
  the session holder, inspect `ao model status --role ROLE` and preview
  `ao model switch --role ROLE --model PROVIDER/MODEL --preview` for idle
  OpenCode only. Apply without --preview after the decision and verify the
  same route and new model. Never replay work automatically. Native clients
  need supported native controls or a separately approved replacement.
- AH 0.2.2 writes ROOT/roles/ROLE/model.json even if skills use a different
  directory map. Check the real path before applying. A local skill profile
  does not redirect preset writes. For AO integration, verify the selected
  preset file is compatible. AO 0.6.0 expects provider/model throughout.


Model presets live in `index/model-presets.json` and are independent of skills,
AO and live client state. Validate, list, preview and export only against an
explicit workspace. OpenCode uses complete `provider/model` identifiers;
other clients use their native model identifiers. Fallbacks are ordered
candidates and are never selected automatically.
Validation is offline schema/identifier validation, not a live availability test.

Save an approved long-term entry with
`ah presets set ROLE --workspace ROOT --client CLIENT --model MODEL`
(repeat `--fallback MODEL` for ordered candidates). Saving changes only the
workspace preset index.

For a deliberate preset change, use `ah presets apply ROLE --workspace ROOT`
with `--objective`, `--task`, `--progress`, `--side-effects`, `--blockers` and
`--next-step`. This only records the planned handoff. The old session must
confirm it stopped writing via `ah presets confirm-stop ROLE --workspace ROOT`;
AH then backs up and updates the role's `model.json`. The user starts the new
session by the client's normal mechanism. Confirm the continuation point with
`ah presets confirm-resume ROLE --workspace ROOT --continuation TEXT`.
Unconfirmed handoffs remain pending. AH never starts a client, edits a route,
or declares a session. `ah presets rollback` restores a saved role config.
Each handoff keeps an independent history entry and backup. Rollback requires
matching state and the exact file version AH applied; it refuses changed files,
missing/corrupt backups or mismatched state instead of overwriting them.

`ah quota diagnose --source SOURCE --snapshot FILE` normalizes a user-provided
local sanitized snapshot. It makes no provider or client calls and sends no
result to AO. AGY groups and pools remain separate. Codex, OpenCode Go and
redacted Claude statusline shapes are supported; unknown or incomplete sources,
stale or untimestamped snapshots, authentication errors and 429 are reported as `unknown`.

### Planned handoff example

Use a real task, effects and continuation point. These commands are separate
milestones. Do not run them as an unattended script.

1. Inspect the current config and live session independently. Preview the
   intended change with `ah presets preview "$ROLE" --workspace "$ROOT" --client opencode --model "$MODEL"`.
   Save the approved default with set as above. Preview again and check the target.
2. Record the plan while the old session can still communicate.

```sh
ah presets apply "$ROLE" --workspace "$ROOT" --objective "$GOAL" --task "$TASK" --progress "$PROGRESS" --side-effects "$EFFECTS" --blockers "$BLOCKERS" --next-step "$NEXT"
```

3. Only after the old session stops writing and confirms, run
   `ah presets confirm-stop "$ROLE" --workspace "$ROOT"`. A timeout is not confirmation.
4. Start the new client, verify the effective model and have the new session
   read back the task, effects and next step. Verify any communication binding.
   Then run `ah presets confirm-resume "$ROLE" --workspace "$ROOT" --continuation "$NEXT"`.
   Report missing confirmations and keep the handoff pending.
