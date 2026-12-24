FROM python:3.12-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    iperf3 wireguard-tools iproute2 iptables curl dnsmasq-base ca-certificates \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /lab
COPY provision.sh gateway.sh probe.py ./
RUN chmod 0755 provision.sh gateway.sh
CMD ["/bin/sh", "/lab/gateway.sh"]
