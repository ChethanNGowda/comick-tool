

here=$(cd "$(dirname "$0")" && pwd)
COMICK_RUN_OS=macos sh "$here/../linux/start.sh"
status=$?
if [ $status -ne 0 ]; then
  printf '  Press Return to close.'
  read -r _
fi
exit $status
