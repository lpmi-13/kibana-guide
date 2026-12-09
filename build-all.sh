#!/usr/bin/env bash
set -euo pipefail

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

# Another copy of this lab that is still running (started from another checkout, or under the project's
# earlier name, elk-microservices-demo) holds the host ports this stack publishes, and `up` would fail
# with "port is already allocated". Two copies can never run side by side, so stop the other one first:
# all of its containers, kept rather than removed, so `docker start` can bring them back. A copy is
# recognised by its services: every version of the lab has had a log-seeder and a browser-telemetry.
# A port held by anything else is named and left alone.
free_lab_ports() {
    local config project port name other services from ids copies="" foreign=""
    config=$(docker compose config)
    project=$(sed -n 's/^name: //p' <<<"$config")
    for port in $(sed -n 's/^ *published: "\{0,1\}\([0-9][0-9]*\)"\{0,1\}$/\1/p' <<<"$config" | sort -un); do
        while IFS=$'\t' read -r name other; do
            [[ -n "$other" && "$other" == "$project" ]] && continue
            if [[ -n "$other" ]]; then
                services=$(docker ps -a --filter "label=com.docker.compose.project=$other" \
                    --format '{{.Label "com.docker.compose.service"}}')
                if grep -qxE 'browser-telemetry|log-seeder' <<<"$services"; then
                    grep -qxF -- "$other" <<<"$copies" || copies+="$other"$'\n'
                    continue
                fi
            fi
            foreign+="  port $port: container $name${other:+ (Compose project $other)}"$'\n'
        done < <(docker ps --filter "publish=$port" --format '{{.Names}}{{"\t"}}{{.Label "com.docker.compose.project"}}')
    done
    if [[ -n "$foreign" ]]; then
        printf 'These ports are held by containers that are not part of this lab:\n%sStop them, then rerun ./build-all.sh.\n' \
            "$foreign" >&2
        exit 1
    fi
    while IFS= read -r other; do
        [[ -n "$other" ]] || continue
        from=$(docker ps -a --filter "label=com.docker.compose.project=$other" \
            --format '{{.Label "com.docker.compose.project.working_dir"}}' | sort -u | sed -n 1p)
        ids=$(docker ps -q --filter "label=com.docker.compose.project=$other")
        [[ -n "$ids" ]] || continue
        printf 'Stopping %s, another copy of this lab%s, which holds the ports this one needs...\n' \
            "$other" "${from:+ (started from $from)}"
        # shellcheck disable=SC2086 # container IDs, one per line
        docker stop $ids >/dev/null
    done <<<"$copies"
}
free_lab_ports

if [[ "${LAB_PREBUILT:-0}" == "1" ]]; then
    docker compose up --no-build -d --wait
else
    docker compose up --build -d --wait
fi

# Runs live only in the scenario controller's memory, so whatever a run it no longer knows left
# behind (an earlier controller's runs, abandoned or completed) can never be reached again: its Kibana
# Space, its indices, aliases and data streams, a fault still held by a service. The controller
# removes them when it starts; ask again here because `up` leaves an unchanged controller running.
# Live runs are never touched. RECLAIM_ORPHANED_RUNS=false keeps them.
printf '\nRemoving Spaces, data and faults left by earlier lab runs...\n'
if ! docker compose exec -T scenario-controller python - <<'PY'
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

if os.getenv("RECLAIM_ORPHANED_RUNS", "true").lower() == "false":
    print("Skipped: RECLAIM_ORPHANED_RUNS=false.")
    sys.exit(0)
request = Request(f"http://localhost:{os.getenv('PORT', '8092')}/api/orphans/reclaim", data=b"{}", method="POST",
                  headers={"Content-Type": "application/json"})
try:
    with urlopen(request, timeout=1800) as response:
        reclaimed = json.load(response)["reclaimed"]
except HTTPError as error:
    sys.exit(f"The scenario controller could not remove them: {error.read().decode(errors='replace')}")
except (OSError, URLError) as error:
    sys.exit(f"The scenario controller did not answer: {error}")
print(f"Removed {len(reclaimed)} left-over lab run(s)." if reclaimed else "No left-over lab runs remain.")
PY
then
    printf 'Warning: left-over lab runs were not removed; the lab still works. Rerun ./build-all.sh to retry.\n' >&2
fi

printf '\nLab ready. Open http://localhost:8090/ in your browser.\n'
