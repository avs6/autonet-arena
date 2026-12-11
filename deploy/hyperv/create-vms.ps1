<#
.SYNOPSIS
Create the two Ubuntu VMs used by profiles/laptop-2vm.yaml.

.DESCRIPTION
Each VM gets a NAT NIC on the Default Switch and a second NIC on a trunk switch
for the lab VLANs. The script creates an internal trunk switch as a placeholder;
for real lab traffic, point $TrunkSwitch at an external switch bound to the
laptop's second NIC (see README.md).

Run from an elevated PowerShell prompt. Install Ubuntu on each VM afterwards.
#>
[CmdletBinding()]
param(
    [string]$IsoPath = "C:\ISOs\ubuntu-24.04-live-server-amd64.iso",
    [string]$VmRoot = "C:\HyperV\ANL4",
    [string]$LanSwitch = "Default Switch",
    [string]$TrunkSwitch = "ANL4-Trunk",
    [int[]]$VlanIds = @(100, 101, 102, 103, 104, 105),
    [int]$MemoryGB = 12,
    [int]$Vcpu = 8,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command New-VM -ErrorAction SilentlyContinue)) {
    throw "Hyper-V PowerShell module not found. Enable Hyper-V in Windows Features."
}
if (-not (Test-Path $IsoPath)) {
    throw "Ubuntu ISO not found: $IsoPath"
}
if (-not (Get-VMSwitch -Name $LanSwitch -ErrorAction SilentlyContinue)) {
    throw "Switch '$LanSwitch' not found."
}
New-Item -ItemType Directory -Force -Path $VmRoot | Out-Null
if (-not (Get-VMSwitch -Name $TrunkSwitch -ErrorAction SilentlyContinue)) {
    Write-Host "Creating internal switch '$TrunkSwitch' (placeholder; replace with an external trunk switch for real lab traffic)."
    New-VMSwitch -Name $TrunkSwitch -SwitchType Internal | Out-Null
}

function New-LabVm {
    param([string]$Name)

    $existing = Get-VM -Name $Name -ErrorAction SilentlyContinue
    if ($existing) {
        if (-not $Force) {
            Write-Host "VM $Name already exists; pass -Force to recreate it."
            return
        }
        Stop-VM -Name $Name -TurnOff -Force -ErrorAction SilentlyContinue
        Remove-VM -Name $Name -Force
    }

    $vhd = Join-Path $VmRoot "$Name.vhdx"
    New-VHD -Path $vhd -SizeBytes 80GB -Dynamic | Out-Null
    New-VM -Name $Name -MemoryStartupBytes ($MemoryGB * 1GB) -VHDPath $vhd `
        -Generation 2 -SwitchName $LanSwitch | Out-Null
    Set-VM -Name $Name -ProcessorCount $Vcpu -StaticMemory
    Add-VMNetworkAdapter -VMName $Name -Name "LabTrunk" -SwitchName $TrunkSwitch
    Set-VMNetworkAdapterVlan -VMName $Name -VMNetworkAdapterName "LabTrunk" `
        -Trunk -AllowedVlanIdList ($VlanIds -join ",") -NativeVlanId 0
    Add-VMDvdDrive -VMName $Name -Path $IsoPath
    $dvd = Get-VMDvdDrive -VMName $Name
    Set-VMFirmware -VMName $Name -FirstBootDevice $dvd
    Start-VM -Name $Name
    Write-Host "Started $Name: NIC1=$LanSwitch, NIC2=$TrunkSwitch (trunk VLANs $($VlanIds -join ','))"
}

New-LabVm -Name "hv1"
New-LabVm -Name "hv2"

Write-Host ""
Write-Host "Next: install Ubuntu 24.04 on each VM, create user 'lab', then run bootstrap.sh as root."
Write-Host "SSH endpoints must match profiles/laptop-2vm.yaml: ssh://lab@hv1 and ssh://lab@hv2."