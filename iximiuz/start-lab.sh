#!/usr/bin/env bash
# Invoked by the playground init task after vm.max_map_count is set.
set -euo pipefail
cd /home/laborant/kibana-guide

cat > .env <<'EOF'
STACK_VERSION=9.5.2
ELASTIC_PASSWORD=local-development-only
LOG_INTERVAL_SECONDS=2
SCENARIO=slow-payments
SCENARIO_SEED=20260822
SCENARIO_AUTO_START=false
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

# A fresh VM has none of the lab's images. Each is loaded just before its container is needed, and that
# container starts while the next one loads. Loading is bound by the disk (about 95 MB/s on iximiuz):
# loading the tarballs in parallel took as long as one after another (47 s). So Elasticsearch boots
# while Kibana's image loads, and Kibana boots while the lab's and Logstash's load. Measured 2026-12-11.
images=/opt/kibana-guide/images
mapfile -t lab_images < <(docker compose config --images)
if ! docker image inspect "${lab_images[@]}" >/dev/null 2>&1; then
  echo "Loading the prebuilt lab images..."
  docker load -q -i "${images}/elasticsearch.tar"
  docker compose up --no-build --no-deps -d elasticsearch
  docker load -q -i "${images}/kibana.tar"
  docker compose up --no-build --no-deps -d kibana
  docker load -q -i "${images}/lab.tar"
  docker load -q -i "${images}/logstash.tar"
fi

LAB_PREBUILT=1 ./build-all.sh
echo "Lab ready. Open the Lab launcher tab."
