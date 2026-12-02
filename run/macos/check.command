

here=$(cd "$(dirname "$0")" && pwd)
COMICK_RUN_OS=macos sh "$here/../linux/check.sh" "$@"
status=$?
# Finder opens this in a Terminal window that closes when it ends, so wait
# for a key when started without arguments.
if [ $# -eq 0 ]; then
  printf '  Press Return to close.'
  read -r _
fi
exit $status
