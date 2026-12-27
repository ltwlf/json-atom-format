#!/usr/bin/env bash
set -euo pipefail
root="${RUNNER_TEMP:?}/interop"
mkdir "$root"
checkout() {
  git init -q "$root/$1"
  git -C "$root/$1" fetch -q --depth=1 "https://github.com/ltwlf/$2.git" "$3"
  git -C "$root/$1" checkout --detach -q FETCH_HEAD
  git -C "$root/$1" log -1 --format="$2 %H"
}
case "$1" in
  pinned)
    checkout ts json-diff-ts 01a1311bd22bedf9bdf560842576158154efa715
    checkout py json-atom-py 5594c7ae4b6abba7b14710099dd0ae61e41a98c0 ;;
  latest)
    checkout ts json-diff-ts refs/heads/master
    checkout py json-atom-py refs/heads/main ;;
  *) exit 1 ;;
esac
cd "$root/ts"
npm ci --ignore-scripts --no-audit --no-fund
npm run build
