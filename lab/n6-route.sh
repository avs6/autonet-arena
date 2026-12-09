#!/bin/sh
set -eu

case "$1" in
    status) ip -j route show exact 10.203.30.0/24 ;;
    fail)
        if [ -n "$(ip route show exact 10.203.30.0/24)" ]; then
            ip route del 10.203.30.0/24 via 10.203.20.2
        fi
        ;;
    restore) ip route replace 10.203.30.0/24 via 10.203.20.2 src 10.203.20.10 ;;
    repair) ip route add 10.203.30.0/24 via 10.203.20.2 src 10.203.20.10 ;;
    *) exit 2 ;;
esac
