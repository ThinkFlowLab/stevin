# hotspot.ps1 start|stop|status — the Windows Mobile hotspot, through the WinRT tethering API,
# from Windows PowerShell 5.1 (WinRT projection; pwsh 7 has none). No elevation needed.
# Prints key=value lines for scripts/tablet.sh: state, ssid, passphrase, band, clients, ip.
param([Parameter(Mandatory=$true)][ValidateSet('start','stop','status')][string]$Action)
$ErrorActionPreference = 'Stop'

Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Await($op, $type) {
  $t = $asTaskGeneric.MakeGenericMethod($type).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result
}

$cp = [Windows.Networking.Connectivity.NetworkInformation,Windows.Networking.Connectivity,ContentType=WindowsRuntime]::GetInternetConnectionProfile()
if ($null -eq $cp) { Write-Output 'error=no internet connection profile: Windows shares an existing connection, so the computer has to be on some network first'; exit 2 }
$tm = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager,Windows.Networking.NetworkOperators,ContentType=WindowsRuntime]::CreateFromConnectionProfile($cp)

if ($Action -eq 'start' -and $tm.TetheringOperationalState -ne 'On') {
  $r = Await ($tm.StartTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
  if ($r.Status -ne 'Success') { Write-Output ("error=hotspot start failed: " + $r.Status + " " + $r.AdditionalErrorMessage); exit 1 }
  Start-Sleep -Seconds 2
}
if ($Action -eq 'stop' -and $tm.TetheringOperationalState -ne 'Off') {
  $r = Await ($tm.StopTetheringAsync()) ([Windows.Networking.NetworkOperators.NetworkOperatorTetheringOperationResult])
  if ($r.Status -ne 'Success') { Write-Output ("error=hotspot stop failed: " + $r.Status + " " + $r.AdditionalErrorMessage); exit 1 }
}

$c = $tm.GetCurrentAccessPointConfiguration()
Write-Output ("state=" + $tm.TetheringOperationalState)
Write-Output ("shares=" + $cp.ProfileName)
Write-Output ("ssid=" + $c.Ssid)
Write-Output ("passphrase=" + $c.Passphrase)
Write-Output ("band=" + $c.Band)
Write-Output ("clients=" + $tm.ClientCount + "/" + $tm.MaxClientCount)
# The hotspot's own address: the ICS adapter, 192.168.137.1 by Windows' default, found rather than assumed.
$ip = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object {
  $_.InterfaceAlias -like 'Local Area Connection*' -and $_.PrefixOrigin -ne 'WellKnown' -and $_.IPAddress -notlike '169.254.*' } | Select-Object -First 1
if ($ip) { Write-Output ("ip=" + $ip.IPAddress); Write-Output ("prefix=" + $ip.PrefixLength) } else { Write-Output 'ip=' }
