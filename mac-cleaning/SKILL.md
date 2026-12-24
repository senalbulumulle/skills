---
name: mac-cleaning
description: Diagnose low disk space on macOS, find large project builds, dependency stores, application and browser caches, macOS System Data, device backups, Codex data and stale Git worktrees, and perform authorized targeted cleanup.
---

# Mac cleaning

Run `python3 scripts/mac_cleaning.py` relative to this skill's directory. The helper needs Python 3.9+ and uses the current user's home and `CODEX_HOME`. Run as the user, without sudo.

## Find the biggest candidates

- Start with `scan` for a read-only ranking. Use `scan --codex-only` for a Codex-only audit. If the user suspects Codex but wants to explain a full disk, compare that result with the full scan. Separate Codex storage from unrelated builds. Use `--limit 0` for all results.
- A full scan checks shared caches and searches common project roots including `~/Local-Project` and `~/Projects` for build output and dependencies. Use `scan --project-root "/absolute/folder"` (repeatable) to replace the default roots, including for projects nested over six levels deep. Use `--no-projects` to skip discovery.
- The default scan includes common app and Chromium profile caches under Application Support. For a full-disk diagnosis or unexplained System Data, use `scan --macos` when the scope permits. This adds sandbox caches, shared caches, logs, updates, virtual memory, device backups, Mail, Messages attachments, Downloads and Trash. Expect possible privacy prompts. Report skipped locations as unknown. Treat these additions as review only and preserve offline data.
- If usage remains unexplained, check `tmutil listlocalsnapshots /` and `diskutil apfs list`. Report snapshot presence separately from measured folder sizes. A snapshot count cannot establish reclaimable bytes.
- Project matches are review only. Inspect large build folders to separate intermediate files from compiled apps and release binaries. For example, inspect a Rust `target` and then its largest profile such as `target/debug`. Report the parent size once. A project built through Codex can occupy far more space than Codex itself.
- To investigate a large folder, run `inspect "/absolute/folder"` to rank its children. For a broader audit, check relevant areas such as ~/Library/Application Support, ~/Library/Developer, project roots and ~/Downloads. Respect the requested scope. Avoid reading file contents or dumping private filenames into chat.
- When relevant, use native inventories such as `docker system df -v` on the intended local context or `brew cleanup --dry-run`. Treat VM disks, container volumes, backups, archives, personal files and unknown directories as review only.
- Show the largest useful opportunities with path, allocated size, what would be lost or rebuilt, and any blockers. Sizes can overlap across scans and APFS can share blocks. Never promise the sum as free space.

## Reclaim space

1. For each proposed supported target, run `preview "/absolute/path"`. The scan identifies possible targets by location. Preview checks eligibility and open files. Confirm the owning app, builds and Codex tasks are idle. A clean Git status alone cannot establish inactivity. If Codex is using its own cache, leave it for a separate terminal after quitting the app.
2. For worktrees, verify the exact checkout is obsolete and belongs to a trusted project. Review its branch or detached commit. The helper requires a registered linked checkout with a commit retained on a branch or remote ref, no lock, local changes, untracked or ignored files, or pending Git operation. Skip uncertain or active checkouts. Never force removal, prune all worktrees or delete a checkout as a directory.
3. Honor any explicit cleanup scope already authorized. For an audit, stop at the report. For ambiguous deletion requests, present the exact candidates and get the user's selection before permanent removal. Mention that cache clearing can require downloads and rebuilds.
4. Use `clean "/absolute/path" --apply` once per approved supported target. It rechecks the path before permanent removal. If blocked, explain why and leave it alone. Never bypass a refusal with recursive deletion. For other developer caches and builds, verify the project, check for active builds and open files, and use the tool's own cleanup command with a dry run where available. Ensure authorization covers the exact scope, including any app bundles or binaries. Preserve Codex sessions, credentials, configuration, SQLite data, skills and plugins.
5. Verify the selected paths and report what changed, skipped items and the observed free-space change. For worktrees also verify the remaining registrations with `git worktree list` in the main repo. Background activity and snapshots may affect reported gains.
