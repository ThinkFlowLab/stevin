# forward.ps1 apply|remove|status — the Windows side of the tablet's route to the workspace server:
#   a portproxy from the computer's hotspot address to the server inside WSL (the WSL address changes
#   at every WSL boot, so `apply` is run again each day and rewrites the entry only when it differs),
#   and one inbound firewall rule for that port, from the hotspot's subnet only (R-18: the office
#   WiFi never sees the workspace, whatever its routing does).
# apply and remove need elevation; scripts/tablet.sh runs them through a UAC prompt. status does not.
# -Ports "8765,8766" does every port in the one elevation: HTTP, and HTTPS for voice on the tablet.
param(
  [Parameter(Mandatory=$true)][ValidateSet('apply','remove','status')][string]$Action,
  [string]$WslIp = '',
  [int]$Port = 8765,
  [string[]]$Ports = @(),
  [string]$Subnet = '192.168.137.0/24',
  [string]$Listen = '0.0.0.0'
)
$ErrorActionPreference = 'Stop'
# -Command hands "8765,8766" over as an array, -File as one string: either way, a list of ports
$list = @($Ports | ForEach-Object { "$_".Split(',') } | Where-Object { $_ } | ForEach-Object { [int]$_ })
if (-not $list) { $list = @($Port) }
# Windows switches the Mobile hotspot off after about five minutes without a client (the
# tablet asleep, or reconnecting). This value keeps it on; the sharing service has to be
# restarted for it to take, which also stops a running hotspot, so tablet.sh starts it again.
$icsKey = 'HKLM:\SYSTEM\CurrentControlSet\Services\icssvc\Settings'
function IdleTimeoutOff { (Get-ItemProperty -Path $icsKey -Name PeerlessTimeoutEnabled -ErrorAction SilentlyContinue).PeerlessTimeoutEnabled -eq 0 }

function Current($Port) {
  $out = netsh interface portproxy show v4tov4 | Out-String
  $m = [regex]::Match($out, "(?m)^\s*(\S+)\s+$Port\s+(\S+)\s+(\d+)\s*$")
  if ($m.Success) { @{ listen = $m.Groups[1].Value; connect = $m.Groups[2].Value; port = $m.Groups[3].Value } } else { $null }
}

foreach ($Port in $list) {
$rule = "Stevin workspace $Port (hotspot only)"
$cur = Current $Port
$fw = Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue
if ($Action -eq 'status') {
  if ($cur) { Write-Output ("portproxy=" + $cur.listen + ":" + $Port + " -> " + $cur.connect + ":" + $cur.port) } else { Write-Output "portproxy=" }
  if ($fw) {
    $addr = ($fw | Get-NetFirewallAddressFilter).RemoteAddress -join ','
    Write-Output ("firewall=" + $fw.Enabled + " " + $fw.Action + " from " + $addr + " (" + $Port + ")")
  } else { Write-Output "firewall=" }
}
if ($Action -eq 'apply') {
  if (-not $WslIp) { Write-Output 'error=apply needs -WslIp'; exit 2 }
  if ($cur -and $cur.listen -eq $Listen -and $cur.connect -eq $WslIp -and [int]$cur.port -eq $Port) {
    Write-Output "portproxy=unchanged ${Listen}:$Port -> ${WslIp}:$Port"
  } else {
    if ($cur) { netsh interface portproxy delete v4tov4 listenaddress=$($cur.listen) listenport=$Port | Out-Null }
    netsh interface portproxy add v4tov4 listenaddress=$Listen listenport=$Port connectaddress=$WslIp connectport=$Port | Out-Null
    Write-Output "portproxy=set ${Listen}:$Port -> ${WslIp}:$Port"
  }
  if ($fw) {
    $addr = ($fw | Get-NetFirewallAddressFilter).RemoteAddress -join ','
    if ($addr -ne $Subnet) { $fw | Set-NetFirewallRule -RemoteAddress $Subnet; Write-Output "firewall=rewritten for $Subnet ($Port)" }
    else { Write-Output "firewall=unchanged (from $Subnet, $Port)" }
  } else {
    New-NetFirewallRule -DisplayName $rule -Direction Inbound -Protocol TCP -LocalPort $Port -RemoteAddress $Subnet -Action Allow -Profile Any | Out-Null
    Write-Output "firewall=added (TCP $Port from $Subnet)"
  }
}
if ($Action -eq 'remove') {
  if ($cur) { netsh interface portproxy delete v4tov4 listenaddress=$($cur.listen) listenport=$Port | Out-Null; Write-Output "portproxy=removed ($Port)" } else { Write-Output "portproxy=none ($Port)" }
  if ($fw) { $fw | Remove-NetFirewallRule; Write-Output "firewall=removed ($Port)" } else { Write-Output "firewall=none ($Port)" }
}
}

if ($Action -eq 'status') {
  if (IdleTimeoutOff) { Write-Output 'idle_timeout=off' } else { Write-Output 'idle_timeout=on (Windows stops the hotspot after ~5 min without a client)' }
  exit 0
}
if ($Action -eq 'apply') {
  # The IP Helper service is what makes portproxy listen at all.
  if ((Get-Service iphlpsvc).Status -ne 'Running') { Start-Service iphlpsvc; Write-Output 'iphlpsvc=started' }
  if (IdleTimeoutOff) { Write-Output 'idle_timeout=unchanged (off)' }
  else {
    if (-not (Test-Path $icsKey)) { New-Item -Path $icsKey -Force | Out-Null }
    Set-ItemProperty -Path $icsKey -Name PeerlessTimeoutEnabled -Value 0 -Type DWord
    Restart-Service icssvc -ErrorAction SilentlyContinue
    Write-Output 'idle_timeout=off (sharing service restarted: the hotspot needs starting again)'
  }
}
exit 0
