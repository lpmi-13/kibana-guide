# Pinned by digest (nginx 1.30.8 on Alpine 3.24, pulled 2026-12-09); update the tag and digest together.
FROM nginx:1.30.8-alpine@sha256:8eb04fe3b385090e9aa02961f77398ad09b6bf33ab07f6669a5bb7acce22c0d3

COPY kibana-gateway/nginx.conf /etc/nginx/nginx.conf.template
COPY kibana-gateway/stamp-coach-version.sh /usr/local/bin/stamp-coach-version.sh
# nginx's entrypoint runs this before every start; it writes the host names nginx.conf allows.
COPY kibana-gateway/lab-allowed-hosts.sh /docker-entrypoint.d/40-lab-allowed-hosts.sh
COPY kibana-gateway/runtime.json /usr/share/nginx/html/incident-coach/runtime.json
COPY kibana-gateway/kibana-prefetch.json /usr/share/nginx/html/incident-coach/kibana-prefetch.json
COPY kibana-coach /usr/share/nginx/html/incident-coach/assets
COPY telemetry/favicon.svg telemetry/favicon.png telemetry/favicon.ico telemetry/apple-touch-icon.png /usr/share/nginx/html/incident-coach/assets/
# nginx.conf names the coach's files by a version made from their content (see the script). The allowed
# hosts are written once here too, with the defaults, so the file exists however nginx is started.
RUN chmod +x /usr/local/bin/stamp-coach-version.sh /docker-entrypoint.d/40-lab-allowed-hosts.sh \
  && stamp-coach-version.sh && ! grep -q __COACH_VERSION__ /etc/nginx/nginx.conf \
  && /docker-entrypoint.d/40-lab-allowed-hosts.sh
