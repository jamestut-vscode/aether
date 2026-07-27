#!/bin/sh

case $0 in
    # if $0 has a slash (rel/abs path), use as-is
    */*) SCRIPT=$0 ;;
    # if invoked by name only (e.g. from $PATH), resolve the lookup path
    *) SCRIPT=$(command -v "$0") || exit 1 ;;
esac

ROOT=$(cd "$(dirname "$SCRIPT")" && pwd) || exit 1

exec "$ROOT/sysroot/loader" --library-path "$ROOT/sysroot" \
    "$ROOT/node.bin" -r "$ROOT/node_preload/preload.js" "$@"
