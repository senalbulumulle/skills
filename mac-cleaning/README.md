# Mac Cleaning

Find out where your Mac’s disk space went, starting with Codex caches and Git worktrees. The skill ranks folders by disk usage, checks individual cleanup candidates and reports the change in free space after removal.

## Start here

Open this folder in Codex and paste the prompt below. If you opened the parent repository, refer to `mac-cleaning/SKILL.md`. If the skill is installed, you can invoke it with `$mac-cleaning`.

```text
Use the Mac Cleaning skill in this folder to show me the 10 biggest items in its scan. Include a separate breakdown for Codex. Show the size, what each item contains and what I would lose or need to rebuild. Stop at the report. Delete nothing.
```

The default scan ranks shared caches, developer tools and project folders together. It checks `~/.cache`, Cargo, Gradle, Go, pnpm, Android, Xcode and VM storage, among others. A large result can contain apps, dependencies, models or virtual disks. Its size is not a savings estimate.

### Investigate a full Mac

The default scan also checks app caches in Application Support and common Chrome, Edge, Brave and Chromium profiles. For a broader read-only report, run

```sh
python3 scripts/mac_cleaning.py scan --macos --limit 20
```

This includes sandboxed app caches, shared caches and logs, updates, virtual memory, Xcode products, device backups, Mail, Messages attachments, Downloads and Trash. macOS may ask for access. Skipped folders leave gaps in the ranking. The report shows folder sizes and cannot reproduce the System Data total in Storage settings. All added locations are review only. Browser caches can contain offline data.

### Find large builds inside projects

The scanner looks for projects up to six directories below `~/Local-Project`, `~/Projects`, `~/Developer`, `~/Code`, `~/Documents/GitHub`, `~/src` and `~/repos`. It recognizes Rust and Maven `target`, Swift `.build`, Gradle, Flutter and CMake builds, Node dependencies, JavaScript builds and Python environments. For ambiguous names like `build` it requires a matching project file. It ranks the outer folder once and skips discovery inside it, symlinks, hidden source directories and nested filesystems.

```text
Use Mac Cleaning to find the largest builds and dependency folders on my Mac. Inspect the biggest build to show how much is in each profile and which apps or binaries a clean would remove. Delete nothing.
```

Use `--project-root` for other locations or deeper projects. Repeat it to search several roots in place of the defaults. Shared caches remain in the report. Use `--no-projects` for a faster inventory or `--codex-only` to restrict the whole scan to Codex.

## More prompts to copy

### Find out why Codex is taking up space

```text
Use Mac Cleaning to audit Codex only. Group the results into caches, worktrees and persistent data. Preview the largest cache candidates and explain any blockers. Keep all sessions, settings, credentials and databases intact. Delete nothing.
```

### Review worktrees after finishing projects

A worktree is a separate checkout of a Git project. Even a clean checkout can still belong to an active task.

```text
Use Mac Cleaning to list my Codex worktrees from largest to smallest. For each trusted project, show the main repository, branch or detached commit, and whether preview passes. Explain which worktrees need attention and ask me which ones are obsolete. Do not remove anything yet.
```

### Make room for an update or a build

```text
Use Mac Cleaning to help me free about 10 GiB. Start with rebuildable caches. Check Xcode, Docker and other developer storage if the caches fall short. Give me a short, prioritized plan with estimated savings and tradeoffs. Wait for my approval before deleting anything.
```

### Investigate one large folder

```text
Use Mac Cleaning to inspect ~/Library/Developer. Rank its five largest children, explain what they are used for and flag anything that could contain original work or archives. Keep this read-only.
```

### Remove one approved cache

After reviewing a preview, replace the placeholder with the exact absolute path from the report. **Removal is permanent and bypasses the Trash.** Close the app using that cache first.

```text
Use Mac Cleaning to recheck and remove only the cache at "<absolute path from the report>". If it is busy or any check fails, leave it alone and explain why. Verify the result and report the observed change in free space.
```

## How to read the results

| Scan label | What it means |
| --- | --- |
| `cache` | A supported cache location for Codex, pip, Go builds, Yarn or npm. Clearing it can mean slower launches, downloads or rebuilds. |
| `worktree?` | A possible Codex checkout. Preview checks Git registration, locks, pending operations, local changes, untracked and ignored files, and whether a branch or remote-tracking reference retains the commit. |
| `review only` | The helper can measure this location but will not remove it. Examples include project builds, dependency folders, session history, Xcode archives and virtual machine disks. A project label such as `Rust build` is a hint based on directory and project file names. |

Preview checks for open files. You still need to confirm that the app or task has finished and that a worktree is no longer needed. The helper uses Git to remove eligible worktrees without force. It skips unsupported targets and refuses removal when it cannot verify inactivity.

Sizes are estimates of allocated disk space. Shared APFS blocks, snapshots and background activity can change how much space you actually recover.

## Optional Terminal commands

Run these read-only examples from this folder on macOS with Python 3.9+, Git, `du` and `lsof`. Use your regular account. The helper uses `CODEX_HOME` when set and otherwise defaults to `~/.codex`.

```sh
python3 scripts/mac_cleaning.py scan --codex-only
python3 scripts/mac_cleaning.py scan --limit 10
python3 scripts/mac_cleaning.py scan --project-root "$HOME/Projects" --project-root "$HOME/Local-Project"
python3 scripts/mac_cleaning.py inspect "$HOME/Library/Developer"
python3 scripts/mac_cleaning.py preview "${CODEX_HOME:-$HOME/.codex}/cache"
```

The last example assumes the Codex cache exists. Only `clean "/absolute/path" --apply` requests deletion. It rechecks one target per invocation.

See [the skill instructions](SKILL.md) for the full workflow and [the helper](scripts/mac_cleaning.py) for the supported paths.
