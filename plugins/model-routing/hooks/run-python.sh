#!/bin/sh
# Launcher: run a hook script with the first working Python 3 found.
# No Python 3 -> drain stdin and exit 0 (fail-open: the hook does nothing).

case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*|CYGWIN*) candidates="py python python3" ;;
  *) candidates="python3 python" ;;
esac

for py in $candidates; do
  command -v "$py" >/dev/null 2>&1 || continue
  # Skip stubs (e.g. the Windows Store alias) and Python 2.
  "$py" -c "import sys; sys.exit(0 if sys.version_info[0] == 3 else 1)" \
    </dev/null >/dev/null 2>&1 || continue
  exec "$py" -I "$@"
done

cat >/dev/null
exit 0
