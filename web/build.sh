#!/bin/sh
# Build the page into web/dist. Runs from any directory; needs Node 22 or later.
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec node "$here/tools/build.mjs"
