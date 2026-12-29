#!/bin/bash
# Checks that history is bisectable: configures, builds and tests every commit in BASE..HEAD, oldest first.
# Usage: tools/check-commits.sh BASE [HEAD]     Extra CMake arguments go in CMAKE_ARGS.
# The tests in LAST_ONLY build the game again themselves, or check the picture comparison with wrong pictures: they run on HEAD
# only, every other test on every commit.
# Works in a temporary worktree, with no display and no sound card. Exits 1 if any commit fails.
set -u
LAST_ONLY='^(presets|fresh-clone|references|references-browser)$'
[ $# -ge 1 ] || { echo "usage: tools/check-commits.sh BASE [HEAD]" >&2; exit 2; }
base=$1
head=${2:-HEAD}
commits=$(git rev-list --reverse "$base..$head") || exit 2
last=${commits##*$'\n'}
[ -n "$commits" ] || { echo "no commits in $base..$head" >&2; exit 2; }
repo=$(git rev-parse --show-toplevel) || exit 2
pomme=$(git rev-parse --path-format=absolute --git-common-dir)/modules/Pomme

export SDL_VIDEO_DRIVER=offscreen SDL_AUDIO_DRIVER=dummy LIBGL_ALWAYS_SOFTWARE=1
unset DISPLAY WAYLAND_DISPLAY
# Every commit starts from a clean tree and an empty build; ccache, if installed, keeps that fast.
command -v ccache >/dev/null && export CMAKE_C_COMPILER_LAUNCHER=ccache CMAKE_CXX_COMPILER_LAUNCHER=ccache CCACHE_NOHASHDIR=1

# Not /tmp: it is often a RAM disk, and a few builds fill it. The tests' temporary files follow TMPDIR too.
export TMPDIR=${TMPDIR:-${XDG_CACHE_HOME:-$HOME/.cache}/waterrace}
mkdir -p "$TMPDIR" && tmp=$(mktemp -d) || exit 2
export CCACHE_BASEDIR=$tmp
trap 'git -C "$repo" worktree remove --force "$tmp/tree" 2>/dev/null; rm -rf "$tmp"' EXIT
git worktree add -q --detach "$tmp/tree" "$base" || exit 2

reference=()
[ -d "$pomme" ] && reference=(--reference "$pomme")

check() {
	local skip=()
	[ "$1" = "$last" ] || skip=(-E "$LAST_ONLY")
	git -C "$tmp/tree" checkout -q --force --detach "$1" &&
	git -C "$tmp/tree" submodule update -q --init --recursive "${reference[@]}" &&
	git -C "$tmp/tree" clean -qffdx &&
	git -C "$tmp/tree" submodule foreach -q --recursive 'git checkout -q --force && git clean -qffdx' &&
	rm -rf "$tmp/build" &&
	# XVFB_RUN: commits before #84 use xvfb-run if they find it, and its parallel calls fail
	cmake -S "$tmp/tree" -B "$tmp/build" -DXVFB_RUN=OFF -DWATERRACE_TESTING=ON ${CMAKE_ARGS:-} &&
	cmake --build "$tmp/build" -j "$(nproc)" &&
	ctest --test-dir "$tmp/build" -j "$(nproc)" --output-on-failure --no-tests=error --timeout 300 "${skip[@]}"
}

failed=0
for commit in $commits; do
	if check "$commit" >"$tmp/log" 2>&1; then result=ok; else result=FAIL; failed=1; fi
	echo "$result $(git log -1 --format='%h %s' "$commit")"
	[ $result = ok ] || tail -n 40 "$tmp/log"
done
exit $failed
