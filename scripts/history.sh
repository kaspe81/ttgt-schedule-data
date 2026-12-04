#!/usr/bin/env bash
# The worktree contains the Page data and sanitized state. Main holds the code.
set -euo pipefail

mode=${1:?usage: history.sh restore|save state-directory}
state=${2:?usage: history.sh restore|save state-directory}
branch=refs/heads/ttgt-state

case "$mode" in
  restore)
    refs=$(git ls-remote --heads origin "$branch")
    if [[ -n "$refs" ]]; then
      git fetch --no-tags origin "$branch"
      git worktree add --detach "$state" FETCH_HEAD
    else
      git worktree add --orphan -b ttgt-state "$state"
    fi
    ;;
  save)
    cd -- "$state"
    git add -A -- public source-state.json additional-teachers.json
    if ! git diff --cached --quiet; then
      git -c user.name='github-actions[bot]' -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
        commit -m 'Update verified TTGT replacements and source status'
    fi
    # Push even when the working tree is clean so a failed push can be retried.
    git push origin "HEAD:$branch"
    ;;
  *)
    exit 2
    ;;
esac
