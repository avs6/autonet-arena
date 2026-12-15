#!/bin/sh
set -eu

for function_type in AMF AUSF UDM UDR NSSF PCF SMF; do
    response="$(curl -fsS --max-time 1 --http2-prior-knowledge \
        "http://nrf:7777/nnrf-nfm/v1/nf-instances?nf-type=$function_type")"
    printf '%s' "$response" | grep -Eq '"totalItemCount":[[:space:]]*[1-9]'
done
