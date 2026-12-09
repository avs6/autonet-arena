#!/bin/sh
set -eu

case "$LAB_DNN" in
    internet|invalid-lab) ;;
    *) echo "Unrecognized demo DNN" >&2; exit 2 ;;
esac

case "$LAB_UE" in
    1|2|3) ;;
    *) echo "Unrecognized lab subscriber" >&2; exit 2 ;;
esac

sed -e "s/^supi:.*/supi: imsi-99970000000000$LAB_UE/" \
    -e "s/^imei:.*/imei: '35693803564380$LAB_UE'/" \
    -e "s/^imeiSv:.*/imeiSv: '437081612581615$LAB_UE'/" \
    -e "s/apn: internet/apn: $LAB_DNN/" /lab/ue.yaml >/tmp/ue.yaml
exec /UERANSIM/build/nr-ue -c /tmp/ue.yaml
