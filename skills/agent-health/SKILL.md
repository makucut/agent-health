---
name: agent-health
description: Inspect role-level skill bindings and manage private and public skill links with the Agent Health CLI.
---

# Agent Health

Use `ah --version` and `ah skills --help` to check capabilities. Use a trusted workspace root containing `index/roles.json` and `index/skill-sources.json`. Do not substitute a user's home directory. Inventory with `ah skills list --workspace ROOT --role ROLE`. This reports configured links, not runtime use.

Preview changes with `--dry-run`. Only apply requested changes.

- `ah skills create NAME --role ROLE --workspace ROOT` creates a private SKILL.md template and a relative link. Complete the template in its source library.
- `ah skills link NAME --role ROLE --workspace ROOT` shares an existing skill. Use `--source ALIAS/path/NAME` if multiple skills share a name. Public sources must already be installed in their configured location.
- `ah skills rm NAME --role ROLE --workspace ROOT` removes just the selected reference and matching symlink. Preserve source files and other roles. Resolve conflicts manually.
- After reviewing and committing source edits, run `ah skills sync --source ALIAS --workspace ROOT` to pin the local Git revision. This command never commits or pushes.
- In a fresh workspace, prepare the configured sources before running `ah skills restore --workspace ROOT`. Verify with `--check`. Never replace unrelated files to make checks pass.
