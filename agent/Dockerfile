FROM python:3.12-slim
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    iperf3 wireguard-tools iproute2 iptables iputils-ping curl bind9-dnsutils ca-certificates \
    && rm -rf /var/lib/apt/lists/*
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /lab
COPY server.py ./
EXPOSE 8090
CMD ["python", "server.py"]
