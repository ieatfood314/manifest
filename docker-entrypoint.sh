#!/bin/sh
set -e

# Chromium runs headed (more reliable against Cloudflare) on a virtual display.
case "$(echo "${SCRAPER_HEADLESS:-false}" | tr '[:upper:]' '[:lower:]')" in
  1|true|yes|on) ;;
  *)
    rm -f /tmp/.X99-lock
    Xvfb :99 -screen 0 1440x1000x24 -nolisten tcp >/dev/null 2>&1 &
    ;;
esac

exec "$@"
