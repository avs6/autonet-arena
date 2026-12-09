#!/bin/sh
set -eu

function_name="$1"
stock="/opt/open5gs/etc/open5gs/$function_name.yaml"
config="/tmp/$function_name.yaml"

# Use the image's SBI and PLMN configuration with a Compose-local database.
sed 's|mongodb://localhost/open5gs|mongodb://db/open5gs|' "$stock" > "$config"

if [ "$function_name" = smf ]; then
    # This standalone 5G core does not have an LTE Diameter peer.
    sed -i '/^[[:space:]]*freeDiameter:/d' "$config"
fi

if [ "$function_name" = upf ]; then
    # Resolve the core-side address explicitly. Interface ordering can change.
    core_interface="$(ip -o -4 addr show | awk '$4 ~ /^10\.203\.10\./ {print $2; exit}')"
    test -n "$core_interface"
    sed -i "s/dev: eth0/dev: $core_interface/g" "$config"
    ip tuntap add name ogstun mode tun
    ip addr add 10.45.0.1/16 dev ogstun
    ip addr add 2001:db8:cafe::1/48 dev ogstun
    ip link set ogstun up
    ip route del default
    /bin/sh /lab/n6-route.sh restore
fi

exec "/opt/open5gs/bin/open5gs-${function_name}d" -c "$config"
