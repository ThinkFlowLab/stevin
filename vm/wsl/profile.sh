# /etc/profile.d/stevin.sh: a window of the Stevin WSL distribution opened from Windows (the Start menu, Windows
# Terminal, `wsl -d Stevin`) shows Stevin's start and opens the page (/usr/lib/stevin/launch). Only for the user
# `stevin`, in an interactive login shell on a terminal, once per window (not in a shell started inside it).
if [ "$(id -u)" = 1000 ] && [ -n "${WSL_DISTRO_NAME:-}" ] && [ -t 1 ] && [ -z "${STEVIN_LAUNCHED:-}" ]; then
  case $- in *i*) export STEVIN_LAUNCHED=1; /usr/lib/stevin/launch --open ;; esac
fi
