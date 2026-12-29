# The one-command install for Windows 11 (or 10, 21H2 or newer) with an NVIDIA card:
#   irm https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/master/scripts/get-windows.ps1 | iex
# It makes a small Ubuntu of its own in WSL 2 and runs get-docker.sh in there, which
# installs Docker Engine and starts the app. Docker Desktop is not needed or touched:
# it cannot give the app the network it needs. See docs/WINDOWS.md.
# Safe to re-run: it updates the app and keeps settings, chats and models.
#
# Runs in Windows PowerShell 5.1, so: ASCII only, no "exit" (it would close the
# window), and no double quotes in arguments to wsl.exe (5.1 drops them).

function Install-VoiceAssistant {
  [CmdletBinding()]
  param(
    [ValidateRange(1024, 65535)][int]$Port, # default 7860, or the next free one
    [ValidatePattern('^[\w.-]+$')][string]$Tag, # an image version, default latest
    [string]$Location, # a folder for the Ubuntu disk, default on C:
    [switch]$NoOllama, # no language model; add one in Settings
    [switch]$Yes, # do not ask before installing
    [switch]$NoOpen # do not open the page at the end
  )
  $ErrorActionPreference = 'Stop'
  $distro = 'pipecat-voice-assistant'
  $ref = if ($env:VOICE_REF) { $env:VOICE_REF } else { 'master' }
  $raw = "https://raw.githubusercontent.com/mdelgert/pipecat-voice-assistant/$ref/scripts/get-docker.sh"
  $utf8 = $env:WSL_UTF8
  $env:WSL_UTF8 = '1' # wsl.exe otherwise prints UTF-16
  try {
    Assert-Computer
    $first = -not (Test-Distro $distro)
    if ($first) {
      Write-Host 'This installs, for you only:'
      Write-Host '  - WSL 2, the part of Windows that runs Linux, if it is missing (asks for administrator rights)'
      Write-Host "  - an Ubuntu of its own, named $distro, with Docker, the app and a language model"
      Write-Host '  - shortcuts on the desktop and in the Start menu'
      Write-Host 'It downloads several gigabytes and needs about 25 GB of disk.'
      Assert-Room $Location
      if (-not $Yes -and (Read-Host 'Continue? [Y/n]') -notmatch '^\s*(y.*)?$') { throw 'Nothing was installed.' }
      if (-not (Install-Wsl)) { return }
      if ($Port) {
        if (-not (Test-FreePort $Port)) { throw "Port $Port is in use. Choose another with -Port." }
      } else {
        $Port = 7860..7880 | Where-Object { Test-FreePort $_ } | Select-Object -First 1
        if (-not $Port) { throw 'Ports 7860 to 7880 are in use. Choose another with -Port.' }
      }
      Write-Host 'Installing Ubuntu...'
      $new = @('--install', 'Ubuntu-24.04', '--name', $distro, '--no-launch', '--version', '2')
      if ($Location) { $new += '--location', $Location }
      Invoke-Wsl $new
      if ($LASTEXITCODE -or -not (Test-Distro $distro)) {
        throw 'Ubuntu did not install; the reason is above. If it mentions virtualization, turn that on in the BIOS. If Windows was just updated, restart it. Then run this installer again.'
      }
    }

    Start-Distro $distro
    $options = @('--yes', '--nvidia', '--no-open')
    if ($Port) { $options += '--port', "$Port" }
    if ($Tag) { $options += '--tag', $Tag }
    if ($NoOllama) { $options += '--no-ollama' }
    if ($first) { Write-Host 'Docker''s installer may suggest Docker Desktop and pause for 20 seconds. Ignore that; it carries on.' }
    # A path of Linux folders only: Windows' own would bring in Docker Desktop's "docker".
    $path = 'PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/usr/lib/wsl/lib'
    $run = 'set -e; command -v curl >/dev/null || { apt-get update; apt-get install -y curl; }; ' +
      'file=$(mktemp); trap ''rm -f $file'' EXIT; curl -fsSL $0 -o $file; bash $file $@'
    Invoke-Wsl (@('-d', $distro, '-u', 'root', '--cd', '/root', '--exec', 'env', $path, 'VOICE_WINDOWS=1',
        "VOICE_REF=$ref", 'bash', '-c', $run, $raw) + $options)
    if ($LASTEXITCODE) { throw 'The app did not install; the reason is above. Running this installer again carries on from here.' }

    $saved = Invoke-Wsl @('-d', $distro, '-u', 'root', '--exec', 'sed', '-n', 's/^PORT=//p',
      '/root/pipecat-voice-assistant-docker/.env') | Select-Object -Last 1
    $url = 'http://localhost:{0}/client/' -f $(if ($saved -match '^\d+$') { $saved } else { 7860 })
    $mode = Invoke-Wsl @('-d', $distro, '-u', 'root', '--exec', 'wslinfo', '--networking-mode')
    if ("$mode".Trim() -eq 'mirrored') {
      Write-Host 'Note: WSL uses mirrored networking on this computer. If the page opens but does not connect, see docs/WINDOWS.md.'
    }
    $start = Add-Shortcuts $distro $url
    Write-Host ''
    Write-Host "Ready: $url"
    Write-Host 'Click the waveform button to talk, or just type. A headset avoids echo.'
    Write-Host '  Start    the Voice Assistant shortcut, also after restarting Windows'
    Write-Host '  Stop     Stop Voice Assistant in the Start menu; frees the graphics card'
    Write-Host '  Update   run this installer again; chats and settings stay'
    if (-not $NoOpen) { & $start }
    $global:LASTEXITCODE = 0
  } catch {
    Write-Host ''
    Write-Host $_.Exception.Message -ForegroundColor Red
    $global:LASTEXITCODE = 1
  } finally {
    $env:WSL_UTF8 = $utf8
  }
}

# 5.1 turns what a program writes to stderr into an error; only its exit code counts.
function Invoke-Wsl([string[]]$Arguments) {
  $ErrorActionPreference = 'Continue'
  & wsl.exe @Arguments
}

function Assert-Computer {
  if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { throw 'This needs a PC with an Intel or AMD processor.' }
  if ([Environment]::OSVersion.Version.Build -lt 19044) {
    throw 'This needs Windows 11, or Windows 10 version 21H2 or newer. Run Windows Update first.'
  }
  $ErrorActionPreference = 'Continue'
  $card = $null
  if (Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue) {
    $card = & nvidia-smi.exe --query-gpu=name,memory.total --format=csv,noheader,nounits 2>$null
    if ($LASTEXITCODE) { $card = $null }
  }
  if (-not $card) {
    if ((Get-CimInstance Win32_VideoController).Name -match 'NVIDIA') {
      throw 'The NVIDIA driver is not working. Install it from https://www.nvidia.com/drivers, restart, then run this installer again.'
    }
    throw 'No NVIDIA graphics card was found. On Windows the app needs one; AMD cards work on Linux only.'
  }
  Write-Host "Graphics card: $(($card | ForEach-Object { "$_ MiB" }) -join '; ')"
}

function Assert-Room([string]$Location) {
  $folder = if ($Location) { $Location } else { $env:LOCALAPPDATA }
  $free = (New-Object IO.DriveInfo ([IO.Path]::GetPathRoot([IO.Path]::GetFullPath($folder)))).AvailableFreeSpace / 1GB
  if ($free -lt 25) {
    Write-Warning ('That disk has {0:N0} GB free. -Location D:\voice would use another one.' -f $free)
  }
}

function Test-Distro([string]$Name) {
  if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { return $false }
  # Input is closed so that a Windows without WSL does not wait for a key.
  $ErrorActionPreference = 'Continue'
  $names = $null | & wsl.exe --list --quiet 2>$null
  return ($LASTEXITCODE -eq 0) -and (@($names | ForEach-Object { "$_".Trim() }) -contains $Name)
}

function Get-WslVersion {
  if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { return $null }
  $ErrorActionPreference = 'Continue'
  $text = ($null | & wsl.exe --version 2>$null) -join "`n"
  if ($LASTEXITCODE -eq 0 -and $text -match '\d+\.\d+\.\d+') { return [version]$Matches[0] }
}

# False when Windows has to restart before the rest.
function Install-Wsl {
  $oldest = [version]'2.4.4' # the first that can name a new Linux
  $version = Get-WslVersion
  if ($version -ge $oldest) { return $true }
  $what = if ($version) { '--update' } else { '--install --no-distribution' }
  Write-Host 'Setting up WSL. Windows asks for administrator rights...'
  $process = Start-Process wsl.exe -ArgumentList $what -Verb RunAs -Wait -PassThru
  if ($version) {
    if ((Get-WslVersion) -ge $oldest) { return $true }
    throw 'WSL is too old and did not update. Run "wsl --update" in a terminal, then run this installer again.'
  }
  if ($process.ExitCode -notin 0, 3010) {
    throw 'WSL did not install. See https://learn.microsoft.com/windows/wsl/install, then run this installer again.'
  }
  Write-Host ''
  Write-Host 'WSL is installed. Restart Windows, then run this same command again to finish.' -ForegroundColor Yellow
  return $false
}

function Test-FreePort([int]$Number) {
  $listener = New-Object Net.Sockets.TcpListener ([Net.IPAddress]::Loopback, $Number)
  $listener.ExclusiveAddressUse = $true
  try { $listener.Start(); return $true } catch { return $false } finally { $listener.Stop() }
}

# WSL stops a Linux that has only services running, so a hidden process holds it open.
# flock lets a second one end at once.
$VoiceKeepAlive = '-d {0} -u root --exec flock -n /run/voice-keep-alive sleep infinity'

function Start-Distro([string]$Name) {
  $init = Invoke-Wsl @('-d', $Name, '-u', 'root', '--exec', 'cat', '/proc/1/comm')
  if ($LASTEXITCODE) { throw "$Name does not start; the reason is above. Restart Windows, then run this installer again." }
  if ("$init".Trim() -ne 'systemd') { # Docker is started by it
    Invoke-Wsl @('-d', $Name, '-u', 'root', '--exec', 'sh', '-c', 'printf ''[boot]\nsystemd=true\n'' >>/etc/wsl.conf')
    Invoke-Wsl @('--terminate', $Name) | Out-Null
  }
  Start-Process wsl.exe -ArgumentList ($VoiceKeepAlive -f $Name) -WindowStyle Hidden
  Invoke-Wsl @('-d', $Name, '-u', 'root', '--exec', 'systemctl', 'is-system-running', '--wait') | Out-Null
}

# Returns the script behind the shortcut: start the app, wait for it, open the page.
function Add-Shortcuts([string]$Name, [string]$Url) {
  $folder = Join-Path $env:LOCALAPPDATA $Name
  $start = Join-Path $folder 'start.ps1'
  New-Item -ItemType Directory -Force $folder | Out-Null
  @"
# Written by get-windows.ps1. Starts the voice assistant and opens its page.
Start-Process wsl.exe -ArgumentList '$($VoiceKeepAlive -f $Name)' -WindowStyle Hidden
for (`$i = 0; `$i -lt 90; `$i++) {
  try { Invoke-WebRequest '$Url' -UseBasicParsing -TimeoutSec 3 | Out-Null; break } catch { Start-Sleep 1 }
}
Start-Process '$Url'
"@ | Set-Content $start -Encoding ASCII

  $shell = New-Object -ComObject WScript.Shell
  $system = Join-Path $env:SystemRoot 'System32'
  $open = @((Join-Path $system 'WindowsPowerShell\v1.0\powershell.exe'),
    "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$start`"")
  $stop = @((Join-Path $system 'wsl.exe'), "--terminate $Name")
  $programs = [Environment]::GetFolderPath('Programs')
  foreach ($item in @(
      @([Environment]::GetFolderPath('Desktop'), 'Voice Assistant', $open),
      @($programs, 'Voice Assistant', $open),
      @($programs, 'Stop Voice Assistant', $stop))) {
    $link = $shell.CreateShortcut((Join-Path $item[0] "$($item[1]).lnk"))
    $link.TargetPath, $link.Arguments = $item[2]
    $link.WindowStyle = 7 # minimised
    $link.Save()
  }
  return [scriptblock]::Create((Get-Content $start -Raw))
}

Install-VoiceAssistant @args
