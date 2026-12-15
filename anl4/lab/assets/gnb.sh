#!/bin/sh
# Supervise nr-gnb. The loop keeps the network namespace (and any transport impairment) alive
# across a gNodeB software restart; see Lab.restart_gnb.
#
# nr-gnb tries its SCTP connection to the AMF once per start and never again, so one that starts
# before the AMF listens would stay without NG for good. End it when that attempt fails, and the
# loop tries again. An association that was set up and then lost never logs this line, so it is
# left alone; a blocked N2 path fails every attempt, so NG stays down until the path is cleared.
while true; do
    # Stale process-table entries make nr-cli wait forever.
    rm -f /tmp/UERANSIM.proc-table/*
    {
        /UERANSIM/build/nr-gnb -c /tmp/ran.yaml 2>&1 | tee /dev/fd/3 |
            grep --line-buffered "SCTP could not connect" |
            while read -r _; do pkill -x nr-gnb; done
    } 3>&1
    sleep 1
done
