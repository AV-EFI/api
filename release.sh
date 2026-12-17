#!/usr/bin/env bash
#
# Release the project and bump version number in the process.
#
# Originally from:
# https://slhck.info/software/2025/10/01/dynamic-versioning-uv-projects.html

set -e

cd "$(dirname "$0")"

FORCE=false

usage() {
    echo "Usage: $0 [options] VERSION"
    echo
    echo "VERSION:"
    echo "  major: bump major version number"
    echo "  minor: bump minor version number"
    echo "  patch: bump patch version number"
    echo
    echo "The release must run from main with a clean working tree."
    echo
    echo "Options:"
    echo "  -f, --force:  force release"
    echo "  -h, --help:   show this help message"
    exit 1
}

# parse args
while [ "$#" -gt 0 ]; do
    case "$1" in
    -f | --force)
        FORCE=true
        shift
        ;;
    -h | --help)
        usage
        ;;
    *)
        break
        ;;
    esac
done

# check if version is specified
if [ "$#" -ne 1 ]; then
    usage
fi

if [ "$1" != "major" ] && [ "$1" != "minor" ] && [ "$1" != "patch" ]; then
    usage
fi

branch=$(git rev-parse --abbrev-ref HEAD)
if [ "$branch" != "main" ]; then
    echo "Error: releases must run from main, not $branch."
    exit 1
fi

# check if git is clean and force is not enabled
if ! git diff-index --quiet HEAD -- && [ "$FORCE" = false ]; then
    echo "Error: git is not clean. Please commit all changes first."
    exit 1
fi

if ! command -v uv &> /dev/null; then
    echo "Error: uv is not installed. Please install uv from https://docs.astral.sh/uv/"
    exit 1
fi

if ! grep -q '^## Unreleased$' CHANGELOG.md; then
    echo "Error: CHANGELOG.md has no '## Unreleased' section."
    exit 1
fi

unreleased=$(awk '
    /^## Unreleased$/ { flag = 1; next }
    /^## / { flag = 0 }
    flag
' CHANGELOG.md)
if ! printf '%s\n' "$unreleased" | grep -q '^- '; then
    echo "Error: the Unreleased section of CHANGELOG.md is empty."
    exit 1
fi

new_version=$(uv version --bump "$1" --dry-run --short)

if git rev-parse -q --verify "refs/tags/v$new_version" > /dev/null; then
    echo "Error: tag v$new_version already exists locally."
    exit 1
fi

if git ls-remote --exit-code --tags origin \
    "refs/tags/v$new_version" > /dev/null 2>&1; then
    echo "Error: tag v$new_version already exists on origin."
    exit 1
fi

echo "Would bump version:"
uv version --bump "$1" --dry-run

# prompt for confirmation
if [ "$FORCE" = false ]; then
    read -p "Do you want to release? [yY] " -n 1 -r
    echo
else
    REPLY="y"
fi
echo

if [[ $REPLY =~ ^[Yy]$ ]]; then
    # replace version number
    uv version --bump "$1"

    # promote the changelog and start a new Unreleased section
    uv run python - "$new_version" <<'PY'
from datetime import date
from pathlib import Path
import sys

version = sys.argv[1]
path = Path("CHANGELOG.md")
text = path.read_text(encoding="utf-8")
heading = "## Unreleased"
replacement = (
    f"## Unreleased\n\n## [{version}] - {date.today().isoformat()}"
)
path.write_text(text.replace(heading, replacement, 1), encoding="utf-8")
PY

    # commit changes
    git add pyproject.toml uv.lock CHANGELOG.md
    git commit -m "chore(release): $new_version"
    git tag -a "v$new_version" -m "v$new_version"

    # push changes
    git push origin main
    git push origin "v$new_version"
else
    echo "Aborted."
    exit 1
fi
