#!/bin/bash
# Checks that history is bisectable: configures, builds and tests every commit in BASE..HEAD, oldest first.
# Usage: tools/check-commits.sh BASE [HEAD]     Extra CMake arguments go in CMAKE_ARGS.
# Works in a temporary worktree, with no display and no sound card. Exits 1 if any commit fails.
set -u
[ $# -ge 1 ] || { echo "usage: tools/check-commits.sh BASE [HEAD]" >&2; exit 2; }
base=$1
head=${2:-HEAD}
commits=$(git rev-list --reverse "$base..$head") || exit 2
[ -n "$commits" ] || { echo "no commits in $base..$head" >&2; exit 2; }
repo=$(git rev-parse --show-toplevel) || exit 2
pomme=$(git rev-parse --path-format=absolute --git-common-dir)/modules/Pomme

export SDL_VIDEO_DRIVER=offscreen SDL_AUDIO_DRIVER=dummy LIBGL_ALWAYS_SOFTWARE=1
unset DISPLAY WAYLAND_DISPLAY
# Every commit starts from a clean tree and an empty build; ccache, if installed, keeps that fast.
command -v ccache >/dev/null && export CMAKE_C_COMPILER_LAUNCHER=ccache CMAKE_CXX_COMPILER_LAUNCHER=ccache CCACHE_NOHASHDIR=1

tmp=$(mktemp -d)
export CCACHE_BASEDIR=$tmp
trap 'git -C "$repo" worktree remove --force "$tmp/tree" 2>/dev/null; rm -rf "$tmp"' EXIT
git worktree add -q --detach "$tmp/tree" "$base" || exit 2

reference=()
[ -d "$pomme" ] && reference=(--reference "$pomme")

check() {
	git -C "$tmp/tree" checkout -q --force --detach "$1" &&
	git -C "$tmp/tree" submodule update -q --init --recursive "${reference[@]}" &&
	git -C "$tmp/tree" clean -qffdx &&
	git -C "$tmp/tree" submodule foreach -q --recursive 'git checkout -q --force && git clean -qffdx' &&
	rm -rf "$tmp/build" &&
	cmake -S "$tmp/tree" -B "$tmp/build" ${CMAKE_ARGS:-} &&
	cmake --build "$tmp/build" -j "$(nproc)" &&
	# shortcut: one test at a time, since parallel xvfb-run calls fail; use -j once no test needs xvfb-run (#84)
	ctest --test-dir "$tmp/build" -j 1 --output-on-failure --no-tests=error --timeout 300
}

failed=0
for commit in $commits; do
	if check "$commit" >"$tmp/log" 2>&1; then result=ok; else result=FAIL; failed=1; fi
	echo "$result $(git log -1 --format='%h %s' "$commit")"
	[ $result = ok ] || tail -n 40 "$tmp/log"
done
exit $failed
