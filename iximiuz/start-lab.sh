#!/usr/bin/env bash
# Invoked by the playground init task after vm.max_map_count is set.
set -euo pipefail
cd /home/laborant/kibana-guide

while IFS= read -r image; do
  if ! docker image inspect "${image}" >/dev/null 2>&1; then
    echo "Loading the prebuilt lab images..."
    docker load -i /opt/kibana-guide/images.tar
    break
  fi
done < <(docker compose config --images)

cat > .env <<'EOF'
STACK_VERSION=9.5.2
ELASTIC_PASSWORD=local-development-only
LOG_INTERVAL_SECONDS=2
SCENARIO=slow-payments
SCENARIO_SEED=20260822
SCENARIO_AUTO_START=true
SCENARIO_TRACK=mvp
KIBANA_GATEWAY_BIND=0.0.0.0
# The lab's services answer only to localhost names, against DNS rebinding from the learner's own browser.
# This VM is reached only through iximiuz's authenticated proxy, under a playground host name that isn't
# fixed here, and no learner's browser can reach its ports directly, so every name is served.
LAB_ALLOW_ANY_HOST=true
PUBLIC_KIBANA_URL=
PUBLIC_LAUNCHER_URL=/launcher
TELEMETRY_KIBANA_URL=same-origin
TELEMETRY_LEARNING_URL=same-origin
# Kibana Quest's playground page. Empty hides the launcher card and the debrief link. The user decided on
# 2026-12-09 that the guide links to the quest only once they say it is ready (plan-docs/KIBANA_QUEST.md,
# G-5): until then leave this empty. When they do, set it to the page the contract's Links line records.
KIBANA_QUEST_URL=
EOF

LAB_PREBUILT=1 ./build-all.sh
echo "Lab ready. Open the Lab launcher tab."
