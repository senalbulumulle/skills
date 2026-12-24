"""Rank macOS disk usage and remove one explicitly selected cache or checkout."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

HOME = Path.home()
CODEX = Path(os.environ.get("CODEX_HOME") or HOME / ".codex").expanduser()
TREES = CODEX / "worktrees"
LIB = HOME / "Library"
APP = LIB / "Application Support/Codex"
CACHES = LIB / "Caches"
CODEX_CACHES = {
    CODEX / "cache", CACHES / "com.openai.codex", CACHES / "Codex",
    *(APP / name for name in ("Cache", "Code Cache", "GPUCache", "DawnGraphiteCache",
                              "DawnWebGPUCache", "ShaderCache", "GrShaderCache")),
}
REMOVABLE = CODEX_CACHES | {
    CACHES / "pip", CACHES / "go-build", CACHES / "Yarn",
    HOME / ".npm/_cacache", HOME / ".cache/pip",
}
INVENTORY = {
    HOME / ".gradle/caches", HOME / ".cargo/registry", HOME / ".m2/repository",
    HOME / ".cargo/git", HOME / ".rustup", HOME / ".gradle/wrapper/dists",
    HOME / ".bun/install/cache", HOME / ".pnpm-store", LIB / "pnpm/store",
    HOME / ".yarn/berry/cache", HOME / "go/pkg/mod", HOME / ".pub-cache",
    HOME / ".android/avd", LIB / "Android/sdk", HOME / ".ollama/models",
    LIB / "Developer/Xcode/DerivedData", LIB / "Developer/Xcode/Archives",
    LIB / "Developer/Xcode/iOS DeviceSupport",
    LIB / "Developer/CoreSimulator", LIB / "Logs", HOME / ".colima",
    LIB / "Containers/com.docker.docker/Data/vms",
}
PROJECT_ROOTS = tuple(HOME / name for name in (
    "Local-Project", "Projects", "Developer", "Code", "Documents/GitHub", "src", "repos",
))
PROJECT_DEPTH = 6
# Names are discovery hints only. Ambiguous names also require a sibling manifest.
PROJECT_DIRS = {
    "node_modules": "Node dependencies", ".next": "Next.js", ".nuxt": "Nuxt",
    ".turbo": "Turborepo", ".parcel-cache": "Parcel", ".vite": "Vite",
    ".venv": "Python environment", ".tox": "tox", ".mypy_cache": "mypy",
    ".pytest_cache": "pytest", ".ruff_cache": "Ruff", ".gradle": "Gradle",
    ".dart_tool": "Dart", ".terraform": "Terraform",
}
BUILD_DIRS = (
    ("target", "Rust build", {"Cargo.toml"}),
    ("target", "Maven build", {"pom.xml"}),
    (".build", "Swift build", {"Package.swift"}),
    ("build", "Gradle build", {"build.gradle", "build.gradle.kts"}),
    ("build", "Flutter build", {"pubspec.yaml"}),
    ("build", "CMake build", {"CMakeLists.txt"}),
    ("dist", "JavaScript build", {"package.json"}),
)


def size_string(n):
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if abs(n) < 1024 or unit == "TiB":
            return f"{n:.1f} {unit}"
        n /= 1024


def children(folder):
    try:
        if folder.resolve() != folder or not folder.is_dir():
            return []
        return list(folder.iterdir())
    except (OSError, RuntimeError) as error:
        print(f"Skipped {folder!s} ({error})", file=sys.stderr)
        return []


def checkout_location(path):
    return TREES in path.parents and len(path.relative_to(TREES).parts) in (1, 2)


def project_storage(roots):
    """Find outermost build and dependency folders without walking their contents."""
    def skipped(error):
        print(f"Skipped project directory ({error})", file=sys.stderr)

    for root in roots:
        try:
            if not root.is_dir() or root.resolve() != root:
                continue
            device = root.stat().st_dev
        except (OSError, RuntimeError) as error:
            skipped(error)
            continue
        for folder, dirs, files in os.walk(root, onerror=skipped):
            parent = Path(folder)
            depth = len(parent.relative_to(root).parts)
            matches = PROJECT_DIRS.copy()
            for name, kind, markers in BUILD_DIRS:
                if name in dirs and markers.intersection(files):
                    matches[name] = kind
            descend = []
            for name in dirs:
                path = parent / name
                try:
                    if path.is_symlink() or path.stat().st_dev != device:
                        continue
                except OSError as error:
                    skipped(error)
                    continue
                if name in matches:
                    yield path, matches[name]
                elif (depth < PROJECT_DEPTH and not name.startswith(".")
                      and name not in {"vendor", "__pycache__"} and not name.endswith(".app")):
                    descend.append(name)
            dirs[:] = descend


def app_caches():
    support = LIB / "Application Support"
    for app in children(support):
        if app != APP:
            for name in ("Cache", "Code Cache", "GPUCache", "CachedData", "CachedExtensionVSIXs"):
                yield app / name, "application cache"
    for browser in ("Google/Chrome", "Microsoft Edge", "BraveSoftware/Brave-Browser", "Chromium"):
        for profile in children(support / browser):
            if profile.name == "Default" or profile.name.startswith("Profile "):
                for name in ("Cache", "Code Cache", "GPUCache", "Service Worker/CacheStorage"):
                    yield profile / name, "browser cache, may include offline data"


def macos_storage():
    yield HOME / ".Trash", "Trash"
    yield HOME / "Downloads", "downloads"
    yield LIB / "Application Support/MobileSync/Backup", "device backups"
    yield LIB / "Messages/Attachments", "message attachments"
    yield LIB / "Mail", "local mail data"
    yield LIB / "Developer/Xcode/Products", "Xcode products"
    for root, suffix in (("Containers", "Data/Library/Caches"), ("Group Containers", "Library/Caches")):
        for app in children(LIB / root):
            yield app / suffix, "sandboxed app caches"
    for path, kind in (("/Library/Caches", "shared caches"), ("/Library/Logs", "shared logs"),
                       ("/Library/Updates", "software updates"), ("/private/var/log", "system logs"),
                       ("/private/var/vm", "virtual memory")):
        yield Path(path), kind


def candidates(codex_only, roots, macos=False):
    paths = CODEX_CACHES | (set(children(CODEX)) - {TREES})
    for group in children(TREES):
        # Codex commonly groups checkouts under worktrees/<id>/<project>.
        nested = [] if (group / ".git").exists() else children(group)
        paths.update(nested or [group])
    if codex_only:
        return dict.fromkeys(paths)
    paths.update(REMOVABLE, INVENTORY, children(CACHES), children(HOME / ".cache"))
    entries = dict.fromkeys(paths)
    entries.update(app_caches())
    if macos:
        entries.update(macos_storage())
    entries.update(project_storage(roots))
    return entries


def usage(path):
    result = subprocess.run(["du", "-skx", str(path)], capture_output=True)
    if result.returncode:
        raise ValueError(f"could not measure {str(path)!r} (incomplete access)")
    return int(result.stdout.split()[0]) * 1024


def report(entries, limit):
    rows = []
    for path, detail in entries.items():
        try:
            if not path.exists() or path.resolve() != path:
                continue
            label = "review only"
            if path in REMOVABLE:
                label = "cache"
            elif checkout_location(path) and (path / ".git").is_file():
                label = "worktree?"
            rows.append((usage(path), label, str(path), detail))
        except (OSError, ValueError, RuntimeError) as error:
            print(f"Skipped {error}", file=sys.stderr)
    print(f"Home volume free space {size_string(shutil.disk_usage(HOME).free)}")
    print(f"Showing {min(limit or len(rows), len(rows))} of {len(rows)} entries by disk usage")
    for size, label, name, detail in sorted(rows, reverse=True)[:limit or None]:
        print(f"{size_string(size):>12}  {label:<12}  {name!r}" + (f"  ({detail})" if detail else ""))


def git(path, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_OPTIONAL_LOCKS="0", GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(
        ["git", "-C", str(path), "-c", "core.fsmonitor=false", "-c",
         "core.hooksPath=/dev/null", *args], env=env, capture_output=True, timeout=60)
    if result.returncode:
        raise ValueError(f"Git could not verify or complete {args[0]} ({result.returncode})")
    return os.fsdecode(result.stdout).rstrip("\n")


def check_checkout(path):
    if not (path / ".git").is_file() or (path / ".git").is_symlink():
        raise ValueError("expected a linked worktree with a regular .git file")
    records = git(path, "worktree", "list", "--porcelain", "-z").split("\0\0")
    main = Path(records[0].split("\0")[0].removeprefix("worktree "))
    matches = [r.split("\0") for r in records[1:] if r.startswith(f"worktree {path}\0")]
    if len(matches) != 1 or main == path or path in main.parents:
        raise ValueError("not a registered secondary checkout")
    if any(field.startswith(("locked", "prunable")) for field in matches[0]):
        raise ValueError("locked or prunable checkout")
    admin = Path(git(path, "rev-parse", "--absolute-git-dir"))
    if any((admin / item).exists() for item in (
        "index.lock", "MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "BISECT_START",
        "rebase-apply", "rebase-merge", "sequencer")):
        raise ValueError("Git operation in progress")
    if git(path, "status", "--porcelain=v1", "-z", "--untracked-files=all",
           "--ignored", "--ignore-submodules=none"):
        raise ValueError("modified, staged, untracked or ignored files present")
    if any(row and row[0] != "H" for row in git(path, "ls-files", "-v", "-z").split("\0")):
        raise ValueError("index flags prevent full verification")
    refs = git(path, "for-each-ref", "--contains=HEAD", "--format=%(refname)",
               "refs/heads", "refs/remotes")
    if not refs:
        raise ValueError("HEAD is not retained by a branch or remote ref")
    print(f"Main repo {str(main)!r}, HEAD {git(path, 'rev-parse', 'HEAD')}, retained by {refs.splitlines()[0]!r}")
    return main


def check_contents(path, checkout):
    def fail(error):
        raise error

    for root, dirs, files in os.walk(path, onerror=fail):
        folder = Path(root)
        if not (checkout and folder == path) and ".git" in dirs + files:
            raise ValueError("embedded Git metadata")
        for name in dirs:
            child = folder / name
            if not child.is_symlink() and os.path.ismount(child):
                raise ValueError("nested mount point")


def validate_location(path):
    if not path.is_absolute() or path.resolve(strict=True) != path or not path.is_dir():
        raise ValueError("use an existing absolute directory without symlinks or traversal")
    if os.path.ismount(path) or path.stat().st_uid != os.getuid():
        raise ValueError("mount point or directory owned by another user")
    for protected in (HOME, HOME / ".codex", CODEX, TREES, Path.cwd(), Path(__file__)):
        if protected.is_relative_to(path) or protected.resolve().is_relative_to(path):
            raise ValueError("target contains a protected or current directory")
    if path not in REMOVABLE and not checkout_location(path):
        raise ValueError("outside the supported cleanup locations")


def validate(path):
    if path in REMOVABLE:
        main = None
    else:
        main = check_checkout(path)
    check_contents(path, main is not None)
    opened = subprocess.run(["lsof", "-nP", "-t", "+D", str(path)],
                            capture_output=True, timeout=90)
    if opened.stdout or opened.stderr or opened.returncode != 1:
        raise ValueError("open files detected or unable to verify inactivity")
    return main


def target(path, apply):
    validate_location(path)
    before = path.stat()
    size = usage(path)
    main = validate(path)
    print(f"{'Worktree' if main else 'Cache'} {str(path)!r} uses {size_string(size)}")
    if not apply:
        print("Preview only. No files removed.")
        return
    free = shutil.disk_usage(path.parent).free
    validate_location(path)
    after = path.lstat()
    if not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns:
        raise ValueError("target changed during checks")
    if main:
        git(main, "worktree", "remove", "--", str(path))
    else:
        if not shutil.rmtree.avoids_symlink_attacks:
            raise ValueError("Python lacks symlink-safe directory removal")
        shutil.rmtree(path)
    if os.path.lexists(path):
        raise ValueError("target still exists or was recreated")
    print(f"Removed {str(path)!r}. Volume free-space change {size_string(shutil.disk_usage(path.parent).free - free)}")


def run():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    for name in ("scan", "inspect", "preview", "clean"):
        sub = actions.add_parser(name)
        if name == "scan":
            sub.add_argument("--macos", action="store_true",
                             help="include shared storage and private user folders (may prompt for access)")
            scope = sub.add_mutually_exclusive_group()
            scope.add_argument("--codex-only", action="store_true", help="scan only Codex storage")
            scope.add_argument("--no-projects", action="store_true", help="skip project discovery")
            scope.add_argument("--project-root", type=Path, action="append", metavar="PATH",
                               help="replace default project roots with an absolute directory (repeatable)")
        else:
            sub.add_argument("path", type=Path)
        if name in ("scan", "inspect"):
            sub.add_argument("--limit", type=int, default=30, help="show top N, 0 for all")
        if name == "clean":
            sub.add_argument("--apply", required=True, action="store_true",
                             help="permanently remove this specific target")
    args = parser.parse_args()
    if not CODEX.is_absolute():
        parser.error("CODEX_HOME must be absolute")
    if args.action in ("scan", "inspect"):
        if args.limit < 0:
            parser.error("limit must be nonnegative")
        if args.action == "inspect":
            if not args.path.is_dir() or args.path.resolve() != args.path:
                parser.error("inspect requires an absolute directory without symlinks")
            entries = dict.fromkeys(children(args.path))
        else:
            for root in args.project_root or ():
                if not root.is_dir() or root.resolve() != root:
                    parser.error("--project-root requires an existing absolute directory without symlinks")
            roots = () if args.no_projects else (args.project_root or PROJECT_ROOTS)
            if args.macos and args.codex_only:
                parser.error("--macos cannot be combined with --codex-only")
            entries = candidates(args.codex_only, roots, args.macos)
        report(entries, args.limit)
    else:
        target(args.path, args.action == "clean")


if __name__ == "__main__":
    try:
        run()
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as error:
        sys.exit(f"Stopped ({error})")
