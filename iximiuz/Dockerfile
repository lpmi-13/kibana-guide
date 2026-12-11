ARG ROOTFS_RELEASE=c36cb070
FROM ghcr.io/iximiuz/labs/rootfs:ubuntu-docker-${ROOTFS_RELEASE}

USER root
ENV HOME=/root

COPY --chown=laborant:laborant kibana-guide /home/laborant/kibana-guide
COPY images/ /opt/kibana-guide/images/

RUN <<'EOS'
set -eu
for cmd in bash docker runuser sysctl; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "missing tool: $cmd" >&2; exit 1; }
done
docker compose version >/dev/null
id laborant | grep -qw docker
for image in elasticsearch kibana logstash lab; do
  runuser -u laborant -- test -r "/opt/kibana-guide/images/$image.tar"
done
runuser -u laborant -- test -x /home/laborant/kibana-guide/iximiuz/start-lab.sh
runuser -u laborant -- test -w /home/laborant/kibana-guide
EOS

USER laborant
ENV HOME=/home/laborant
