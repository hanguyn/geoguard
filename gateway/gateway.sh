#!/bin/sh
set -eu
umask 077
IFACE=geoguard0
UNDERLAY_IP="${GEOGUARD_UNDERLAY_IP:?}"
# The device matching this container's address is the lab underlay.
OUT_IF="$(ip -o -4 addr show | awk -v ip="$UNDERLAY_IP" '$4 ~ ("^" ip "/") {print $2; exit}')"
[ -n "$OUT_IF" ] || { echo 'Gateway underlay interface not found' >&2; exit 1; }
ip link add "$IFACE" type wireguard
wg set "$IFACE" private-key /keys/private listen-port 51820 peer "$(cat /keys/peer-public)" allowed-ips 10.66.77.2/32
ip -4 address add 10.66.77.1/24 dev "$IFACE"
ip link set "$IFACE" mtu 1420 up
# Rules exist only in this dedicated gateway's network namespace.
iptables -w -P FORWARD DROP
iptables -w -A FORWARD -i "$IFACE" -o "$OUT_IF" -s 10.66.77.2/32 -j ACCEPT
iptables -w -A FORWARD -i "$OUT_IF" -o "$IFACE" -d 10.66.77.2/32 -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -w -t nat -A POSTROUTING -s 10.66.77.2/32 -o "$OUT_IF" -j MASQUERADE
# Lab-only network impairment applies to this gateway's egress, including the
# encrypted WireGuard packets and isolated underlay measurements.
DELAY_MS="${GEOGUARD_DELAY_MS:?}"
LOSS_PCT="${GEOGUARD_LOSS_PCT:?}"
tc qdisc replace dev "$OUT_IF" root netem delay "${DELAY_MS}ms" loss "${LOSS_PCT}%"
exec python /lab/probe.py
