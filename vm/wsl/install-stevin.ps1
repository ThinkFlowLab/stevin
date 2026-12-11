# install-stevin.ps1: Stevin on Windows in one command, as the WSL distribution "Stevin" (vm/README.md).
#
#   irm https://github.com/<owner>/<repo>/releases/download/<tag>/install-stevin.ps1 | iex
#
# or downloaded first: powershell -ExecutionPolicy Bypass -File install-stevin.ps1 [-From <address or folder>] [-Dir <folder>]
#   -From  where the parts are, instead of the release: a web address, or a folder they were copied to
#   -Dir   where they are downloaded and joined; by default %LOCALAPPDATA%\Stevin\install
#
# 1. WSL: installed when missing (wsl --install --no-distribution, after which Windows restarts and this is run again),
#    updated when older than 2.4.4, the first that installs from a file (wsl --update); and the memory it gives Linux:
#    Stevin needs 8 GB and WSL gives half the computer's unless %UserProfile%\.wslconfig says otherwise, so a smaller
#    share is offered a line `memory=8GB` there.
# 2. The image's parts, each under GitHub's limit of 2 GiB per file, downloaded with curl.exe; a download that broke
#    goes on where it stopped when this is run again; each part is checked against its sha256 below.
# 3. The parts joined into the image, each deleted once copied, and the image checked against its sha256: on a
#    mismatch it is deleted and nothing is installed.
# 4. A distribution called Stevin that is already there is replaced only on a yes; then wsl --install --from-file, the
#    image deleted, and Stevin opened: its first launch asks for a password, the model service and its key.
#
# Everything runs in one function, which ends with `return` and never with `exit`: under `irm | iex` this runs in the
# caller's own window, which `exit` would close. Windows PowerShell 5.1 runs it as well as PowerShell 7.
param([string]$From = '', [string]$Dir = '')

# @build@ vm/wsl_release.py replaces this line with $Release, $Image and $Parts (names, sizes, sha256)

function Install-Stevin {
  param([string]$From, [string]$Dir)
  $ErrorActionPreference = 'Continue'      # a native command's stderr is not an error; every failure is checked below
  $env:WSL_UTF8 = '1'                      # wsl.exe writes UTF-8 instead of UTF-16
  $GiB = [int64]1073741824
  $MinWslVersion = [version]'2.4.4'
  $Need = 8 * $GiB                         # Stevin's setup needs 8 GB in Linux, and refuses below 7 GiB as the kernel counts it

  function Say([string]$Text) { Write-Host "stevin: $Text" }
  function Ask([string]$Question) {
    $a = Read-Host "stevin: $Question [y/N]"
    return ("$a".Trim() -match '^(y|yes)$')
  }
  function Gb([double]$Bytes) { return [math]::Round($Bytes / $GiB, 1) }
  function Sha256([string]$Path) { return (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash }

  function Get-WslVersion {
    if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { return $null }
    $out = & wsl.exe --version 2>$null
    if ($LASTEXITCODE -ne 0) { return $null }       # WSL not installed, or Windows' inbox WSL, which has no --version
    foreach ($line in @($out)) {
      if ("$line" -match '(\d+)\.(\d+)\.(\d+)') { return [version]"$($Matches[1]).$($Matches[2]).$($Matches[3])" }
    }
    return $null
  }

  # the memory .wslconfig gives Linux ([wsl2] memory=), in bytes; $null when it says nothing
  function Get-WslMemory([string]$Config) {
    if (-not (Test-Path -LiteralPath $Config)) { return $null }
    $section = ''
    foreach ($line in Get-Content -LiteralPath $Config) {
      if ($line -match '^\s*\[(.+)\]\s*$') { $section = $Matches[1].Trim().ToLower(); continue }
      if ($section -eq 'wsl2' -and $line -match '^\s*memory\s*=\s*([0-9.]+)\s*([KMGT]?B?)\s*$') {
        $unit = @{ '' = 1; 'B' = 1; 'K' = 1KB; 'KB' = 1KB; 'M' = 1MB; 'MB' = 1MB; 'G' = 1GB; 'GB' = 1GB; 'T' = 1TB; 'TB' = 1TB }
        return [double]$Matches[1] * $unit[$Matches[2].ToUpper()]
      }
    }
    return $null
  }

  # `memory=` set under [wsl2] in .wslconfig, every other line kept
  function Set-WslMemory([string]$Config, [string]$Value) {
    $lines = @()
    if (Test-Path -LiteralPath $Config) { $lines = @(Get-Content -LiteralPath $Config) }
    $out = New-Object System.Collections.Generic.List[string]
    $section = ''; $done = $false; $seen = $false
    foreach ($line in $lines) {
      if ($line -match '^\s*\[(.+)\]\s*$') {
        if ($section -eq 'wsl2' -and -not $done) { $out.Add("memory=$Value"); $done = $true }
        $section = $Matches[1].Trim().ToLower()
        if ($section -eq 'wsl2') { $seen = $true }
        $out.Add($line); continue
      }
      if ($section -eq 'wsl2' -and $line -match '^\s*memory\s*=') {
        if (-not $done) { $out.Add("memory=$Value"); $done = $true }
        continue
      }
      $out.Add($line)
    }
    if (-not $done) {
      if (-not $seen) { if ($out.Count -gt 0) { $out.Add('') }; $out.Add('[wsl2]') }
      $out.Add("memory=$Value")
    }
    Set-Content -LiteralPath $Config -Value $out -Encoding ASCII
  }

  # ---- 1. WSL, its version and its memory ----
  $version = Get-WslVersion
  if (-not $version) {
    Say 'WSL is not installed, or it is the old one built into Windows, which cannot install Stevin.'
    if (Ask 'Install WSL now (wsl --install --no-distribution)? Windows asks for permission, and then to restart.') {
      & wsl.exe --install --no-distribution
      Say 'Once Windows has restarted, run this command again.'
    } else {
      Say 'Nothing was changed. Stevin needs WSL: wsl --install --no-distribution installs it.'
    }
    return
  }
  if ($version -lt $MinWslVersion) {
    Say "WSL $version is older than $MinWslVersion, the first that installs a distribution from a file."
    if (-not (Ask 'Update WSL now (wsl --update)?')) { Say 'Nothing was changed. wsl --update updates it.'; return }
    & wsl.exe --update
    $version = Get-WslVersion
    if (-not $version -or $version -lt $MinWslVersion) { Say "WSL is still older than $MinWslVersion; nothing else was changed."; return }
  }
  Say "WSL $version"

  $ram = [double](Get-CimInstance -ClassName Win32_ComputerSystem).TotalPhysicalMemory
  $config = Join-Path $env:USERPROFILE '.wslconfig'
  $set = Get-WslMemory $config
  $given = if ($set) { $set } else { $ram / 2 }
  if ($given -lt 7 * $GiB) {
    $how = if ($set) { "$config gives it" } else { 'WSL gives it half of the computer''s' }
    if ($ram -lt $Need + 2 * $GiB) {
      Say "This computer has $(Gb $ram) GB of memory: Stevin needs 8 GB for Linux and Windows needs some too, so it does not fit. Nothing was changed."
      return
    }
    Say "Stevin needs 8 GB of memory in Linux; $how, $(Gb $given) GB of $(Gb $ram) GB."
    if (-not (Ask "Write memory=8GB under [wsl2] in $config?")) {
      Say "Nothing was changed: with $(Gb $given) GB, Stevin's setup refuses to go on."
      return
    }
    Set-WslMemory $config '8GB'
    Say "$config now gives Linux 8 GB, from WSL's next start."
    if (Ask 'Stop WSL now, so that it starts again with 8 GB (wsl --shutdown; every distribution that runs stops)?') {
      & wsl.exe --shutdown
    } else {
      Say 'WSL takes the 8 GB once it has stopped: wsl --shutdown, or a restart of Windows.'
    }
  }

  # ---- 2. the parts ----
  if (-not $Dir) { $Dir = Join-Path $env:LOCALAPPDATA 'Stevin\install' }
  $ownDir = -not (Test-Path -LiteralPath $Dir) -or $Dir -eq (Join-Path $env:LOCALAPPDATA 'Stevin\install')
  New-Item -ItemType Directory -Force -Path $Dir | Out-Null
  $source = if ($From) { $From.TrimEnd('/', '\') } else { $Release }
  $web = $source -match '^https?://'
  $imagePath = Join-Path $Dir $Image.Name
  $total = ($Parts | Measure-Object -Property Size -Sum).Sum
  $largest = ($Parts | Measure-Object -Property Size -Maximum).Maximum

  if ((Test-Path -LiteralPath $imagePath) -and (Get-Item -LiteralPath $imagePath).Length -eq $Image.Size -and (Sha256 $imagePath) -eq $Image.Sha256) {
    Say "The image is already here and checked: $imagePath"
  } else {
    $free = ([System.IO.DriveInfo]::new([System.IO.Path]::GetPathRoot((Resolve-Path -LiteralPath $Dir).Path))).AvailableFreeSpace
    $needDisk = $total + $largest + 20 * $GiB     # the parts, the image as it is joined, and the distribution installed
    if ($free -lt $needDisk) {
      Say "The disk of $Dir has $(Gb $free) GB free; the download, its joining and Stevin installed need about $(Gb $needDisk) GB. Nothing was changed."
      return
    }
    Say "$($Parts.Count) parts, $(Gb $total) GB, from $source into $Dir. A download that breaks goes on where it stopped when this is run again."
    $n = 0
    foreach ($p in $Parts) {
      $n += 1
      $dest = Join-Path $Dir $p.Name
      if ((Test-Path -LiteralPath $dest) -and (Get-Item -LiteralPath $dest).Length -gt $p.Size) { Remove-Item -LiteralPath $dest }
      $have = if (Test-Path -LiteralPath $dest) { (Get-Item -LiteralPath $dest).Length } else { 0 }
      if ($have -lt $p.Size) {
        Say "part $n of $($Parts.Count): $($p.Name)"
        if ($web) {
          & curl.exe --fail --location --retry 5 --retry-delay 5 --continue-at - --output $dest "$source/$($p.Name)"
          if ($LASTEXITCODE -ne 0) {
            Say "The download of $($p.Name) stopped (curl exit $LASTEXITCODE). Run this command again: it goes on where it stopped."
            return
          }
        } else {
          Copy-Item -LiteralPath (Join-Path $source $p.Name) -Destination $dest -Force
        }
      }
      if ((Get-Item -LiteralPath $dest).Length -ne $p.Size -or (Sha256 $dest) -ne $p.Sha256) {
        Remove-Item -LiteralPath $dest
        Say "$($p.Name) is not the release's file (its size or sha256 differs), so it was deleted and nothing was installed. Run this command again."
        return
      }
    }

    # ---- 3. joined and checked ----
    Say "Joining the parts into $($Image.Name), each deleted once it is copied."
    $joining = "$imagePath.joining"
    $outStream = [System.IO.File]::Open($joining, [System.IO.FileMode]::Create)
    try {
      foreach ($p in $Parts) {
        $part = Join-Path $Dir $p.Name
        $inStream = [System.IO.File]::OpenRead($part)
        try { $inStream.CopyTo($outStream) } finally { $inStream.Close() }
        Remove-Item -LiteralPath $part
      }
    } finally { $outStream.Close() }
    if ((Get-Item -LiteralPath $joining).Length -ne $Image.Size -or (Sha256 $joining) -ne $Image.Sha256) {
      Remove-Item -LiteralPath $joining
      Say 'The joined image is not the release''s (its sha256 differs), so it was deleted and nothing was installed. Run this command again.'
      return
    }
    Move-Item -LiteralPath $joining -Destination $imagePath -Force
    Say "The image is checked: sha256 $($Image.Sha256.Substring(0, 12))..."
  }

  # ---- 4. installed ----
  $names = @(& wsl.exe --list --quiet 2>$null | ForEach-Object { "$_".Trim([char]0, ' ') } | Where-Object { $_ })
  if ($names -contains 'Stevin') {
    Say 'A distribution called Stevin is installed already. Replacing it deletes everything in it: its pages, its key and its settings. Export the pages you want to keep first.'
    if (-not (Ask 'Replace it?')) {
      Say "Nothing was installed. The image stays at $imagePath; run this command again to install it."
      return
    }
    & wsl.exe --unregister Stevin
    if ($LASTEXITCODE -ne 0) { Say "wsl --unregister Stevin did not succeed (exit $LASTEXITCODE); nothing was installed."; return }
  }
  & wsl.exe --install --from-file $imagePath --no-launch
  if ($LASTEXITCODE -ne 0) {
    Say "wsl --install --from-file did not succeed (exit $LASTEXITCODE). The image stays at $imagePath; run this command again to install it."
    return
  }
  Remove-Item -LiteralPath $imagePath
  if ($ownDir -and -not (Get-ChildItem -LiteralPath $Dir -Force)) { Remove-Item -LiteralPath $Dir }   # never a folder of the user's
  Say 'Stevin is installed. Its first launch asks for a password for the user stevin, the model service and its key; later, open Stevin from the Start menu.'
  & wsl.exe --distribution Stevin
}

Install-Stevin -From $From -Dir $Dir
