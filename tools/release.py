#!/usr/bin/env python3
"""Make a release in one go, the same way every time.

    python3 tools/release.py bump 1.12.0        set the version everywhere it lives
    python3 tools/release.py check              version in step, clean tree, the full test suite
    python3 tools/release.py build              the packages, the update zip and SHA256SUMS (dist/)
    python3 tools/release.py publish NOTES.md   dry run: shows what would be published
    python3 tools/release.py publish NOTES.md --yes
                                                tag v<version>, push it, create the GitHub release
                                                with every package (needs the gh command)

The version lives in six places: wowgold/version.py, web/app.js (UI_VERSION), the addon's
Core.lua (ns.version) and its three .toc files. tests/test_web.py checks they agree."""
import argparse
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPO = "Floproast500/wowgold-finder"
FEED_TAG = "feed"  # the shared price data's prerelease: never an app release
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")

# (file, pattern, replacement): each pattern must match exactly once
PLACES = [
    ("wowgold/version.py", r'^VERSION = "[^"]+"', 'VERSION = "{v}"'),
    ("web/app.js", r"^const UI_VERSION = '[^']+'", "const UI_VERSION = '{v}'"),
    ("addon/WoWGoldFinder/Core.lua", r'^ns\.version = "[^"]+"', 'ns.version = "{v}"'),
    ("addon/WoWGoldFinder/WoWGoldFinder.toc", r"^## Version: .+$", "## Version: {v}"),
    ("addon/WoWGoldFinder/WoWGoldFinder_Forever.toc", r"^## Version: .+$", "## Version: {v}"),
    ("addon/WoWGoldFinder/WoWGoldFinder_Camelot.toc", r"^## Version: .+$", "## Version: {v}"),
]


def current(root=ROOT):
    text = (root / "wowgold" / "version.py").read_text(encoding="utf-8")
    return re.search(r'^VERSION = "([^"]+)"', text, re.M).group(1)


def versions(root=ROOT):
    """{file: version} as each place says it."""
    out = {}
    for rel, pat, _ in PLACES:
        text = (root / rel).read_text(encoding="utf-8")
        m = re.search(pat, text, re.M)
        out[rel] = re.sub(r"^.*?(\d+\.\d+\.\d+).*$", r"\1", m.group(0)) if m else None
    return out


def bump(new, root=ROOT):
    """Set the version in every place. Refuses a malformed or lower version."""
    if not VERSION_RE.match(new):
        raise ValueError(f"not a version: {new!r} (use 1.12.0)")
    old = current(root)
    if tuple(map(int, new.split("."))) <= tuple(map(int, old.split("."))):
        raise ValueError(f"{new} isn't newer than {old}")
    for rel, pat, rep in PLACES:
        p = root / rel
        text = p.read_text(encoding="utf-8")
        text, n = re.subn(pat, rep.format(v=new), text, count=1, flags=re.M)
        if n != 1:
            raise RuntimeError(f"{rel}: the version line wasn't found")
        p.write_text(text, encoding="utf-8", newline="\n" if not rel.endswith(".toc") else None)
    return old


def check(root=ROOT, run_tests=True):
    problems = []
    vs = versions(root)
    if len(set(vs.values())) != 1:
        problems.append("versions differ: " + ", ".join(f"{k}={v}" for k, v in vs.items()))
    dirty = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], cwd=root,
                           capture_output=True, text=True).stdout.strip()
    if dirty:
        problems.append("uncommitted changes:\n" + dirty)
    if run_tests and not problems:
        r = subprocess.run([sys.executable, "-m", "unittest", "discover", "-s", "tests"], cwd=root)
        if r.returncode:
            problems.append("the test suite failed")
    return problems


def assets(version, dist):
    """The files a release carries, in a fixed order; missing ones are reported."""
    names = [f"WoWGold-Finder-{version}-{kind}" for kind in
             ("windows-installer.zip", "linux-installer.run", "linux-x64.tar.gz", "source.zip", "update.zip")]
    names.append("SHA256SUMS.txt")
    return [dist / n for n in names]


def publish_cmds(version, notes, dist):
    """The commands publishing runs: tag, push the tag, create the release with every package."""
    tag = f"v{version}"
    if tag == FEED_TAG or version == FEED_TAG:
        raise ValueError("the feed tag is the price data, not a release")
    files = [str(p) for p in assets(version, dist)]
    return [
        ["git", "tag", "-a", tag, "-m", f"WoW Gold Finder {version}"],
        ["git", "push", "origin", "HEAD", tag],
        ["gh", "release", "create", tag, "--repo", REPO, "--title", f"WoW Gold Finder {version}",
         "--notes-file", str(notes), "--latest", *files],
    ]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bump")
    b.add_argument("version")
    sub.add_parser("check")
    sub.add_parser("build")
    p = sub.add_parser("publish")
    p.add_argument("notes", help="release notes (Markdown file)")
    p.add_argument("--yes", action="store_true", help="really publish (otherwise a dry run)")
    a = ap.parse_args(argv)

    if a.cmd == "bump":
        old = bump(a.version)
        print(f"{old} -> {a.version} in {len(PLACES)} places. Commit it, then: release.py check")
        return 0
    if a.cmd == "check":
        problems = check()
        for x in problems:
            print("✗", x)
        print("✓ ready to build" if not problems else "")
        return 1 if problems else 0
    if a.cmd == "build":
        return subprocess.run([sys.executable, str(ROOT / "tools" / "build_portable.py")], cwd=ROOT).returncode
    if a.cmd == "publish":
        version, dist, notes = current(), ROOT / "dist", Path(a.notes)
        missing = [p.name for p in assets(version, dist) if not p.exists()]
        if missing:
            print("✗ not built yet:", ", ".join(missing), "(run: release.py build)")
            return 1
        if not notes.exists():
            print(f"✗ no notes file: {notes}")
            return 1
        problems = check(run_tests=False)
        if problems:
            for x in problems:
                print("✗", x)
            return 1
        cmds = publish_cmds(version, notes, dist)
        for c in cmds:
            print(("$ " if a.yes else "(dry run) $ ") + " ".join(c))
            if a.yes:
                subprocess.run(c, cwd=ROOT, check=True)
        if not a.yes:
            print("Nothing published. Add --yes to publish.")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
