# 에이전트 폴더의 연결 프로그램(acp-term)만 최신으로 바꿉니다.
# references, 대화 기록(.chat), md 파일, 결과물은 건드리지 않습니다.
#
# 워크스페이스 화면의 [업데이트] 줄이 알려 주는 명령으로 실행됩니다.
# Windows PowerShell 5.1 에서 돌아가도록 씁니다 (??, 삼항 연산자, -Encoding utf8NoBOM 금지).
# 이 파일은 UTF-8 (BOM 있음) 이어야 5.1 이 한글을 깨지 않고 읽습니다.
param(
  [Parameter(Mandatory = $true)][string]$Site,
  [Parameter(Mandatory = $true)][string]$Folder,
  [int]$Port = 18888
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"   # 5.1 의 진행 막대는 내려받기를 아주 느리게 합니다
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$utf8 = New-Object System.Text.UTF8Encoding($false)
$Site = $Site.TrimEnd("/")

function Say([string]$text) { Write-Host "[업데이트] $text" }
function Fail([string]$text) { Write-Host "[업데이트] $text" -ForegroundColor Red; exit 1 }

function Stop-Bridge {
  # 켜져 있는 연결 프로그램을 끕니다 (이 포트를 쓰는 node 만).
  foreach ($p in @($Port, ($Port + 1))) {
    $owners = @()
    try { $owners = @(Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction Stop | Select-Object -ExpandProperty OwningProcess -Unique) } catch { }
    foreach ($id in $owners) {
      $proc = Get-Process -Id $id -ErrorAction SilentlyContinue
      if ($proc -and $proc.ProcessName -eq "node") {
        Say "켜져 있던 연결 프로그램을 끕니다 (포트 $p)"
        Stop-Process -Id $id -Force
      }
    }
  }
  Start-Sleep -Milliseconds 800
}

$acp = Join-Path $Folder "acp-term"
$serverPath = Join-Path $acp "server.js"
if (-not (Test-Path $serverPath)) { Fail "에이전트 폴더가 아닙니다 ($acp\server.js 가 없습니다). 폴더 경로를 확인하세요." }

# 1) 새 파일을 임시 폴더에 모두 받습니다. 하나라도 실패하면 아무것도 바꾸지 않습니다.
$temp = Join-Path ([IO.Path]::GetTempPath()) ("af-bridge-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $temp | Out-Null
try {
  Say "최신 파일 목록을 받는 중: $Site/bridge/files.txt"
  $listPath = Join-Path $temp "files.txt"
  try {
    Invoke-WebRequest -UseBasicParsing -Uri "$Site/bridge/files.txt" -OutFile $listPath
  } catch {
    Fail ("사이트에서 파일 목록을 받지 못했습니다. 인터넷 연결과 사이트 배포(publish_web.ps1)를 확인하세요: " + $_.Exception.Message)
  }
  $names = @([IO.File]::ReadAllLines($listPath, $utf8) | ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^[A-Za-z0-9._-]+$' })
  if ($names.Count -eq 0 -or -not ($names -contains "server.js")) { Fail "파일 목록이 비었거나 이상합니다. 사이트 배포(publish_web.ps1)를 먼저 했는지 확인하세요." }
  foreach ($name in $names) {
    $out = Join-Path $temp $name
    try {
      Invoke-WebRequest -UseBasicParsing -Uri "$Site/bridge/$name" -OutFile $out
    } catch {
      Fail ("$name 을 받지 못했습니다. 아무것도 바꾸지 않았습니다: " + $_.Exception.Message)
    }
    $bytes = [IO.File]::ReadAllBytes($out)
    if ($bytes.Length -lt 2 -or ($bytes[0] -eq 0x1f -and $bytes[1] -eq 0x8b)) { Fail "$name 이 비었거나 압축된 채로 받아졌습니다. 아무것도 바꾸지 않았습니다." }
  }
  Say ("받은 파일 " + $names.Count + "개")

  # 2) 원래 server.js 에서 사이트 주소 목록을 옮겨 옵니다.
  $oldServer = [IO.File]::ReadAllText($serverPath, $utf8)
  $m = [regex]::Match($oldServer, '(?s)\[process\.env\.ACP_ORIGIN\]\s*:\s*(\[.*?\])\s*\)\.map')
  if ($m.Success) { $origins = $m.Groups[1].Value } else { $origins = '["' + $Site + '"]' }
  $newServerPath = Join-Path $temp "server.js"
  $newServer = [IO.File]::ReadAllText($newServerPath, $utf8)
  if (-not $newServer.Contains("__ALLOWED_ORIGINS__")) { Fail "받은 server.js 가 예상과 다릅니다. 바꾸지 않았습니다." }
  [IO.File]::WriteAllText($newServerPath, $newServer.Replace("__ALLOWED_ORIGINS__", $origins), $utf8)
  Say "사이트 주소: $origins"

  # 3) 지금 파일을 백업하고 새 파일로 바꿉니다. 중간에 실패하면 되돌립니다.
  $backup = Join-Path $acp ("_backup\" + (Get-Date -Format "yyyyMMdd_HHmmss"))
  New-Item -ItemType Directory -Path $backup -Force | Out-Null
  foreach ($name in $names) {
    $current = Join-Path $acp $name
    if (Test-Path $current) { Copy-Item $current (Join-Path $backup $name) -Force }
  }
  Say "백업: $backup"

  $packageChanged = $false
  $oldPackage = Join-Path $acp "package.json"
  if ($names -contains "package.json" -and (Test-Path $oldPackage)) {
    # 설치할 패키지(dependencies)가 달라졌을 때만 npm install 을 돌립니다.
    $oldDeps = ([IO.File]::ReadAllText($oldPackage, $utf8) | ConvertFrom-Json).dependencies | ConvertTo-Json -Compress
    $newDeps = ([IO.File]::ReadAllText((Join-Path $temp "package.json"), $utf8) | ConvertFrom-Json).dependencies | ConvertTo-Json -Compress
    $packageChanged = ($oldDeps -ne $newDeps)
  }

  try {
    foreach ($name in $names) { Copy-Item (Join-Path $temp $name) (Join-Path $acp $name) -Force }
  } catch {
    foreach ($file in Get-ChildItem $backup) { Copy-Item $file.FullName (Join-Path $acp $file.Name) -Force }
    Fail ("바꾸다 실패해 원래대로 되돌렸습니다: " + $_.Exception.Message)
  }
  Say "연결 프로그램 파일을 바꿨습니다. references · 대화 기록 · md 파일은 그대로입니다."

  # 4) 켜져 있던 연결 프로그램을 끕니다. 파일을 다 바꾼 뒤에 끄므로,
  #    혹시 워크스페이스 [터미널] 안에서 실행해 여기서 끊겨도 교체는 끝나 있습니다.
  Stop-Bridge

  if ($packageChanged) {
    Say "필요한 패키지가 바뀌어 설치합니다 (1분쯤)"
    Push-Location $acp
    try { & npm install --no-audit --no-fund } finally { Pop-Location }
  }
}
finally {
  Remove-Item $temp -Recurse -Force -ErrorAction SilentlyContinue
}

# 5) 다시 켭니다. 새 창에 새 연결 코드가 뜹니다.
Say "연결 프로그램을 다시 켭니다. 새 창에 뜬 연결 코드를 화면에 넣으세요."
Start-Process -FilePath (Join-Path $acp "start.cmd") -WorkingDirectory $acp
