#!/usr/bin/env bash
# Release the checked out commit of main.
#
# The version is written to manifest.json in a commit that only the tag points to, so main never gets
# commits from here. Running this again for a released commit does not make another release.
set -euo pipefail

manifest=custom_components/vesitili/manifest.json
git fetch --quiet --force --tags origin

tag=$(git tag --list 'v*' --contains HEAD --sort=version:refname | sed -n 1p)
if [[ -z $tag ]]; then
  tag=v$(git tag --list | python3 .github/scripts/set_version.py "$manifest")
  git add "$manifest"
  git -c user.name='github-actions[bot]' \
    -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
    commit --quiet --allow-empty -m "Release $tag"
  git tag "$tag"
  git push origin "refs/tags/$tag"
fi

if gh release view "$tag" >/dev/null 2>&1; then
  echo "$tag is already released"
  exit
fi

previous=$(git tag --list 'v*' --sort=-version:refname | grep -vFx "$tag" | sed -n 1p || true)
# Skip the version commit itself
git log --no-merges --format='- %s' "${previous:+$previous..}$tag^" |
  gh release create "$tag" --verify-tag --title "$tag" --notes-file -
