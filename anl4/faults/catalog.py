"""The current real lab fault fixtures and their operator descriptions."""

CATALOG = {
    "n6-outage": {
        "name": "N6 route outage",
        "description": "Remove the UPF route to the edge app while the subscriber stays registered with an active PDU session.",
    },
    "dnn-mismatch": {
        "name": "DNN mismatch",
        "description": "Give UE-02 an unprovisioned DNN. Registration succeeds, but only that subscriber loses its PDU session.",
    },
    "edge-app-down": {
        "name": "Edge application outage",
        "description": "Stop the edge HTTP service. All PDU sessions stay active and the UPF retains its N6 route.",
    },
    "gnb-down": {
        "name": "gNodeB outage",
        "description": "Stop the shared gNodeB. The three subscribers lose their access path while the edge app stays healthy.",
    },
}
FAULTS = tuple(CATALOG)

# Kept separate from the four legacy Compose controls.
MANAGED_CATALOG = {
    "fiber-cut": ("C-RAN fronthaul cut", "site"),
    "upf-down": ("UPF stopped", "site"),
    "gnb-down": ("gNodeB stopped", "cell"),
    "edge-down": ("Edge app stopped", "site"),
    "n3-blackhole": ("N3 link isolated", "cell"),
    "n6-route-lost": ("UPF edge route withdrawn", "site"),
    "return-route-lost": ("Router UE return route withdrawn", "site"),
    "n2-sctp-loss": ("N2 SCTP blocked", "cell"),
    "n4-pfcp-loss": ("N4 PFCP blocked", "site"),
    "n3-mtu-mismatch": ("N3 path MTU mismatch", "cell"),
    "nrf-down": ("NRF unavailable", "cell"),
    "udr-down": ("UDR unavailable", "cell"),
    "ausf-down": ("AUSF unavailable", "cell"),
    "pcf-down": ("PCF unavailable", "cell"),
    "subscriber-deprovisioned": ("Lab subscribers removed", "cell"),
    "wrong-subscriber-key": ("Lab subscriber authentication key mismatch", "cell"),
    "tac-not-served": ("gNodeB advertises an unsupported TAC", "cell"),
    "upf-cpu-starved": ("UPF CPU throttled", "site"),
    "ue-pool-exhausted": ("UE address pool at capacity", "site"),
    "n3-reorder-duplicate": ("N3 packet duplication", "cell"),
    "n3-reorder": ("N3 packet reordering", "cell"),
    "registration-storm": ("Concurrent UE registrations", "region"),
}
