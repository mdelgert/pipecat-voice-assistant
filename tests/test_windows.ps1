# scripts/get-windows.ps1 against stand-in commands: nothing is installed or started.
# In Windows PowerShell:  powershell -ExecutionPolicy Bypass -File tests\test_windows.ps1
$script = [scriptblock]::Create((Get-Content (Join-Path $PSScriptRoot '..\scripts\get-windows.ps1') -Raw))
$env:LOCALAPPDATA = Join-Path ([IO.Path]::GetTempPath()) "voice-test-$PID"
New-Item -ItemType Directory $env:LOCALAPPDATA | Out-Null
$failed = 0
$log = New-Object Collections.ArrayList
$folders = 'Desktop', 'Programs', 'Programs' | ForEach-Object { [Environment]::GetFolderPath($_) }
$links = @()
for ($i = 0; $i -lt 3; $i++) { $links += Join-Path $folders[$i] ('Voice Assistant.lnk', 'Voice Assistant.lnk', 'Stop Voice Assistant.lnk')[$i] }
if ($links | Where-Object { Test-Path $_ }) { throw 'The assistant is installed here; its shortcuts would be replaced.' }

function wsl.exe {
  $line = $args -join ' '
  [void]$log.Add("wsl $line")
  $global:LASTEXITCODE = 0
  if ($line -eq '--version') { if ($state.wsl) { "WSL version: $($state.wsl)" } else { $global:LASTEXITCODE = 1 } }
  elseif ($line -eq '--list --quiet') { 'Ubuntu'; if ($state.distro) { 'pipecat-voice-assistant' } }
  elseif ($line -like '--install Ubuntu*') { $state.distro = $true }
  elseif ($line -like '*/proc/1/comm') { 'systemd' }
  elseif ($line -like '*get-docker.sh*') { $global:LASTEXITCODE = $state.fails }
  elseif ($line -like '*s/^PORT=*') { $state.port }
  elseif ($line -like '*networking-mode') { 'nat' }
}
function nvidia-smi.exe { if ($state.card) { $global:LASTEXITCODE = 0; 'Test GPU, 16000' } else { $global:LASTEXITCODE = 9 } }
function Get-CimInstance { [pscustomobject]@{Name = $state.video} }
function Read-Host { $state.answer }
function Invoke-WebRequest {}
function Start-Process {
  [void]$log.Add("start $args")
  if ("$args" -match '--update') { $state.wsl = '2.6.1' }
  [pscustomobject]@{ExitCode = 0}
}
function Run([hashtable]$With, [string]$Options = '') {
  $script:state = @{wsl = '2.6.1'; distro = $false; card = $true; video = 'Intel'; answer = ''; fails = 0; port = '7860'}
  foreach ($key in $With.Keys) { $state[$key] = $With[$key] }
  $log.Clear()
  $script:out = (Invoke-Expression "& `$script $Options *>&1" | Out-String) # options as typed
  $script:code = $LASTEXITCODE
  $script:calls = $log -join "`n"
}
function Check([string]$Name, [bool]$Passed) {
  if ($Passed) { "PASS  $Name" } else { "FAIL  $Name`n$out`n$calls"; $script:failed = 1 }
}

Run @{}
Check 'a first install makes its own Ubuntu and runs the Linux installer in it' ($code -eq 0 -and
  $calls -match 'wsl --install Ubuntu-24.04 --name pipecat-voice-assistant --no-launch' -and
  $calls -match 'get-docker.sh --yes --nvidia --no-open --port 78\d\d')
Check 'without Windows folders in its path, which hold Docker Desktop' ($calls -match 'env PATH=\S+/usr/lib/wsl/lib VOICE_WINDOWS=1' -and $calls -notmatch '/mnt/')
Check 'it is kept running, and the page opens' ($calls -match 'sleep infinity' -and $calls -match 'start http://localhost:7860/client/')
Check 'there are shortcuts to start and stop it' (@($links | Where-Object { Test-Path $_ }).Count -eq 3)
$shell = New-Object -ComObject WScript.Shell
Check 'which do that' ($shell.CreateShortcut($links[0]).Arguments -match 'start\.ps1"$' -and
  $shell.CreateShortcut($links[2]).Arguments -eq '--terminate pipecat-voice-assistant')
Check 'WSL is not touched when it is new enough' ($calls -notmatch 'RunAs')

Run @{distro = $true; port = '7870'}
Check 'a re-run updates it and keeps the port' ($code -eq 0 -and $calls -notmatch '--install|--port' -and $calls -match 'localhost:7870')
Run @{} "-Tag 9.9.9 -Port 7871 -NoOllama -NoOpen -Location '$env:LOCALAPPDATA'"
Check 'options are passed on' ($code -eq 0 -and $calls -match '--port 7871 --tag 9.9.9 --no-ollama' -and
  $calls -match '--location ' -and $calls -notmatch 'start http')
Run @{answer = 'n'}
Check 'nothing is installed without a yes' ($code -eq 1 -and $calls -notmatch 'install')
Run @{wsl = $null}
Check 'a missing WSL is installed as administrator, then Windows restarts' ($calls -match '--install --no-distribution' -and
  $calls -match 'RunAs' -and $out -match 'Restart Windows' -and $calls -notmatch 'Ubuntu')
Run @{wsl = '2.0.9'}
Check 'an old WSL is updated first' ($code -eq 0 -and $calls -match 'RunAs' -and $calls -match '--install Ubuntu')
Run @{card = $false; video = 'AMD Radeon'}
Check 'without an NVIDIA card it stops' ($code -eq 1 -and $out -match 'No NVIDIA' -and $calls -eq '')
Run @{card = $false; video = 'NVIDIA GeForce'}
Check 'a missing driver is explained' ($code -eq 1 -and $out -match 'driver is not working' -and $calls -eq '')
Run @{fails = 1}
Check 'a failed install says so' ($code -eq 1 -and $out -match 'did not install' -and $out -notmatch 'Ready')
$listener = New-Object Net.Sockets.TcpListener ([Net.IPAddress]::Loopback, 7860)
$listener.Start()
Run @{}
Check 'a port in use on Windows is passed over' ($calls -match '--port 78(6[1-9]|7\d|80)')
Run @{} '-Port 7860'
Check 'and refused when asked for' ($code -eq 1 -and $out -match 'in use' -and $calls -notmatch '--install')
$listener.Stop()

Remove-Item $links
Remove-Item -Recurse $env:LOCALAPPDATA
exit $failed
