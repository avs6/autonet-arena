# Two-VM laptop rehearsal (`profiles/laptop-2vm.yaml`)

This creates the two Hyper-V Ubuntu VMs that `laptop-2vm` expects: `hv1`
(control + core) and `hv2` (RAN), each with a NAT NIC and a second NIC trunked
to the lab VLANs.

## Prerequisites

- Windows 11 Pro with Hyper-V enabled, and an elevated PowerShell prompt.
- Ubuntu 24.04 LTS Server ISO.
- An external Hyper-V switch bound to the laptop's second physical NIC for real
  lab traffic. The script creates an **internal** switch named `ANL4-Trunk` as a
  placeholder; replace it (or pass `-TrunkSwitch` an existing external switch)
  before expecting VLAN traffic to leave the host.
- VLAN IDs for management, core, N3, N6 and fronthaul, from the infrastructure
  team. Pass them with `-VlanIds`.

## Create the VMs

```powershell
.\create-vms.ps1 `
  -IsoPath "C:\ISOs\ubuntu-24.04-live-server-amd64.iso" `
  -TrunkSwitch "ANL4-Trunk" `
  -VlanIds 100,101,102,103,104,105
```

Install Ubuntu on each VM. Create user `lab` and add your SSH key. Then copy
`bootstrap.sh` to each VM and run it as root:

```bash
SSH_PUBLIC_KEY="$(cat ~/.ssh/id_ed25519.pub)" sudo -E ./bootstrap.sh
```

`cloud-init.yaml` is an optional NoCloud seed if you prefer an unattended image;
replace the SSH key placeholder. Manual install plus `bootstrap.sh` is the
simpler path.

## Verify

```bash
ssh lab@hv1 "docker version --format '{{.Server.Version}}' && ip -br link"
ssh lab@hv2 "docker version --format '{{.Server.Version}}' && ip -br link"
```

Then, from the repo:

```bash
python -m anl4 plan --scenario dev-managed --profile laptop-2vm
```

The plan must show both C-RAN pods on the RAN host (`hv2`) and the core on
`hv1`.

## Current limitation

The deployer in this build targets **one Docker Engine**. The `laptop-2vm`
profile plans correctly (placement, driver selection, addresses), but
`anl4 up --profile laptop-2vm` refuses to run until the driver-based
multi-host reconciler (Milestone 2 workstream 1C) lands. Use the `laptop`
profile for a live deployment today.

The intended exit test, once 1C is in place: `dev-managed` across `hv1`/`hv2`
with N2, N4 and UDR-to-MongoDB crossing hosts on ipvlan, and stopping `hv2`'s
Docker marking its elements `unreachable` and reconverging.