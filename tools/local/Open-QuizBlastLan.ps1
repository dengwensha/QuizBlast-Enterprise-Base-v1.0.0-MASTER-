[CmdletBinding()]
param(
    [string]$InterfaceAlias,
    [switch]$NoLaunch,
    [switch]$SelfTest
)
$ErrorActionPreference = 'Stop'

function Resolve-QBLanOrigin {
    param([object[]]$Candidates, [string]$PreferredInterface)
    $eligible = @($Candidates | Where-Object {
        $parsed = $null
        [System.Net.IPAddress]::TryParse([string]$_.IP, [ref]$parsed) -and
        $parsed.AddressFamily -eq [System.Net.Sockets.AddressFamily]::InterNetwork -and
        -not [System.Net.IPAddress]::IsLoopback($parsed) -and
        $_.IP -notmatch '^(169\.254\.|0\.)'
    })
    if ($PreferredInterface) {
        $eligible = @($eligible | Where-Object { $_.Alias -eq $PreferredInterface })
    }
    $addresses = @($eligible | Select-Object -ExpandProperty IP -Unique)
    if ($addresses.Count -ne 1) {
        $choices = ($eligible | ForEach-Object { "$($_.Alias)=$($_.IP)" }) -join ', '
        throw "Expected exactly one eligible LAN IPv4 address; found $($addresses.Count). Candidates: $choices. Use -InterfaceAlias if ambiguous."
    }
    return "http://$($addresses[0]):5173"
}

if ($SelfTest) {
    $wifi = [pscustomobject]@{Alias='Wi-Fi'; IP='192.168.1.202'}
    $ethernet = [pscustomobject]@{Alias='Ethernet'; IP='10.0.0.42'}
    $invalid = @(
        [pscustomobject]@{Alias='Loopback'; IP='127.0.0.1'},
        [pscustomobject]@{Alias='APIPA'; IP='169.254.1.2'},
        [pscustomobject]@{Alias='IPv6'; IP='::1'}
    )
    if ((Resolve-QBLanOrigin -Candidates (@($wifi) + $invalid)) -ne 'http://192.168.1.202:5173') { throw 'Wi-Fi selection failed' }
    if ((Resolve-QBLanOrigin -Candidates @($wifi,$ethernet) -PreferredInterface 'Ethernet') -ne 'http://10.0.0.42:5173') { throw 'Explicit selection failed' }
    foreach ($case in @(
        @{Candidates=@($wifi,$ethernet); PreferredInterface=''},
        @{Candidates=$invalid; PreferredInterface=''},
        @{Candidates=@($wifi); PreferredInterface='Missing'}
    )) {
        $rejected = $false
        try { $null = Resolve-QBLanOrigin @case } catch { $rejected = $true }
        if (-not $rejected) { throw 'Ambiguous or invalid candidate was accepted' }
    }
    $wifi.IP = '192.168.43.105'
    if ((Resolve-QBLanOrigin -Candidates @($wifi)) -ne 'http://192.168.43.105:5173') { throw 'Changed IP selection failed' }
    Write-Host 'LAN QR launcher selection self-test PASS'
    return
}

# Run on the Windows host, not inside Docker. Never select a Docker bridge address.
$adapters = @(Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' })
$candidates = @(
    foreach ($adapter in $adapters) {
        $configuration = Get-NetIPConfiguration -InterfaceIndex $adapter.ifIndex
        if (-not $InterfaceAlias -and -not $configuration.IPv4DefaultGateway) { continue }
        foreach ($address in @($configuration.IPv4Address)) {
            if ($address -and $address.AddressState -eq 'Preferred') {
                [pscustomobject]@{ Alias=$adapter.Name; IP=$address.IPAddress }
            }
        }
    }
)
$origin = Resolve-QBLanOrigin -Candidates $candidates -PreferredInterface $InterfaceAlias
$response = Invoke-RestMethod -Uri "$origin/api/" -TimeoutSec 10
if ($response.status -ne 'running') { throw 'QuizBlast API is not ready' }
Write-Host "LAN QR origin: $origin"
Write-Host 'API readiness PASS. Verify phone access and QR on the same network.'
if (-not $NoLaunch) { Start-Process $origin }
