#!/bin/sh
# Write the host names the gateway answers to; nginx.conf includes the file and refuses every other name.
# DNS rebinding: a web page whose own domain is re-pointed at 127.0.0.1 reaches the published ports under
# that domain's name, so only the names the lab is reached by are served. LAB_ALLOWED_HOSTS adds names
# (comma-separated: a LAN address, say). LAB_ALLOW_ANY_HOST=true serves every name, for a machine no
# learner's browser reaches directly (the iximiuz VM, reached only through iximiuz's authenticated proxy).
# The image runs this at build (so the file always exists) and nginx's entrypoint runs it at every start.
set -euf  # -f: a listed name such as [fe80::1] is never matched against file names
out=${LAB_ALLOWED_HOSTS_FILE:-/etc/nginx/lab-allowed-hosts.conf}
{
  echo '# Written by lab-allowed-hosts.sh from LAB_ALLOWED_HOSTS and LAB_ALLOW_ANY_HOST.'
  echo 'map $host $lab_host_allowed {'
  if [ "${LAB_ALLOW_ANY_HOST:-false}" = "true" ]; then
    echo '  default 1;'
  else
    echo '  default 0;'
    for name in localhost 127.0.0.1 '[::1]' ::1 kibana-gateway $(printf '%s' "${LAB_ALLOWED_HOSTS:-}" | tr ',' ' '); do
      name=$(printf '%s' "$name" | tr 'A-Z' 'a-z')
      case "$name" in
        ''|*[!]a-z0-9.:[-]*) echo "lab-allowed-hosts: ignoring '$name' (not a host name)" >&2; continue ;;
      esac
      echo "  \"$name\" 1;"
    done
  fi
  echo '}'
} > "$out"
