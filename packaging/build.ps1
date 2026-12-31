<#
.SYNOPSIS
  부동산 매물 쇼츠 제작기 설치판 빌드: PyInstaller(onedir) → Inno Setup 설치 파일 → version.json

.DESCRIPTION
  1) 파이썬 환경 준비 (.venv 사용, -CleanVenv 이면 build\venv 를 새로 만든다) + pyinstaller 설치
  2) 아이콘 생성 → PyInstaller 빌드 (dist\RealEstateShorts\RealEstateShorts.exe)
  3) Inno Setup(ISCC.exe)이 있으면 설치 파일 생성 (dist\installer\RealEstateShorts-Setup-<버전>.exe), 없으면 건너뜀
  4) 설치 파일의 SHA-256 을 출력하고 tools\make_version_json.py 로 dist\version.json 생성

.PARAMETER CleanVenv       build\venv 에 깨끗한 빌드 환경을 새로 만든다
.PARAMETER SkipInstaller   Inno Setup 컴파일과 version.json 을 건너뛴다
.PARAMETER InstallerUrl    설치 파일을 올릴 https 주소(GitHub Releases). 생략하면 git 원격 주소로 추정한다
.PARAMETER Notes           version.json 의 변경 내용(여러 줄)
.PARAMETER PrivateKey      Ed25519 비공개 키 파일(PEM). 주면 version.json 에 서명을 넣는다
.PARAMETER MinVersion      이 버전보다 낮으면 필수 업데이트로 표시
#>
[CmdletBinding()]
param(
    [switch]$CleanVenv,
    [switch]$SkipInstaller,
    [string]$InstallerUrl,
    [string[]]$Notes = @(),
    [string]$PrivateKey,
    [string]$MinVersion
)

$ErrorActionPreference = 'Continue'  # 외부 프로그램(PyInstaller)의 stderr 로그를 오류로 보지 않고, 종료 코드를 직접 검사한다
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Step($msg) { Write-Host "`n== $msg" -ForegroundColor Cyan }

# --- 버전 (realestate/version.py 가 단일 출처)
$verLine = Select-String -Path 'realestate\version.py' -Pattern '^__version__\s*=\s*"([^"]+)"' | Select-Object -First 1
if (-not $verLine) { throw 'realestate\version.py 에서 __version__ 을 찾을 수 없습니다' }
$version = $verLine.Matches[0].Groups[1].Value
Write-Host "버전 $version"

# --- 파이썬 환경
Step '빌드 환경 준비'
if ($CleanVenv) {
    if (Test-Path 'build\venv') { Remove-Item 'build\venv' -Recurse -Force }
    python -m venv 'build\venv'
    $py = Join-Path $root 'build\venv\Scripts\python.exe'
    & $py -m pip install --upgrade pip
    & $py -m pip install ".[build]"
} else {
    $py = Join-Path $root '.venv\Scripts\python.exe'
    if (-not (Test-Path $py)) { throw '.venv 가 없습니다. python -m venv .venv 후 pip install -e ".[build]" 하거나 -CleanVenv 를 쓰세요' }
    & $py -c "import PyInstaller" 2>$null
    if ($LASTEXITCODE -ne 0) { & $py -m pip install 'pyinstaller>=6.10' }
}

# --- 글꼴 (라이선스 때문에 저장소에 없다)
$fonts = @(Get-ChildItem 'public\fonts' -File -ErrorAction SilentlyContinue | Where-Object { $_.Extension -in '.ttf', '.otf', '.woff2' })
if ($fonts.Count -eq 0) {
    Write-Warning 'public\fonts 에 글꼴 파일이 없습니다. 번들에 글꼴이 포함되지 않으며 영상 자막은 시스템 글꼴로 대체됩니다 (README 의 글꼴 안내 참고).'
} else {
    Write-Host "글꼴 $($fonts.Count)개 포함: $($fonts.Name -join ', ')"
}

# --- 아이콘 + PyInstaller
Step '아이콘 생성'
& $py 'packaging\make_icon.py' 'build\app.ico'
if ($LASTEXITCODE -ne 0) { throw '아이콘 생성 실패' }

Step 'PyInstaller 빌드'
if (Test-Path 'dist\RealEstateShorts') { Remove-Item 'dist\RealEstateShorts' -Recurse -Force }
& $py -m PyInstaller 'packaging\realestate.spec' --noconfirm --clean --distpath dist --workpath 'build\pyi'
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller 빌드 실패' }
$exe = 'dist\RealEstateShorts\RealEstateShorts.exe'
if (-not (Test-Path $exe)) { throw "$exe 가 만들어지지 않았습니다" }
$sizeMb = [math]::Round((Get-ChildItem 'dist\RealEstateShorts' -Recurse -File | Measure-Object Length -Sum).Sum / 1MB, 1)
Write-Host "만들었습니다: $exe (폴더 전체 $sizeMb MB)"

if ($SkipInstaller) { Write-Host '-SkipInstaller: 설치 파일 만들기를 건너뜁니다.'; return }

# --- Inno Setup
Step '설치 파일(Inno Setup) 만들기'
$iscc = @(
    (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:ProgramFiles 'Inno Setup 6\ISCC.exe'),
    (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6\ISCC.exe')
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) {
    $cmd = Get-Command iscc.exe -ErrorAction SilentlyContinue
    if ($cmd) { $iscc = $cmd.Source }
}
if (-not $iscc) {
    Write-Warning 'Inno Setup 6(ISCC.exe)를 찾지 못해 설치 파일은 만들지 않았습니다. https://jrsoftware.org/isdl.php 에서 설치한 뒤 다시 실행하세요.'
    Write-Host "PyInstaller 결과(dist\RealEstateShorts)는 그대로 실행할 수 있습니다."
    return
}
& $iscc "/DAppVersion=$version" 'packaging\installer.iss'
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup 컴파일 실패' }
$setup = "dist\installer\RealEstateShorts-Setup-$version.exe"
if (-not (Test-Path $setup)) { throw "$setup 가 만들어지지 않았습니다" }
$hash = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
Write-Host "설치 파일: $setup"
Write-Host "SHA-256  : $hash"

# --- version.json
Step 'version.json 만들기'
if (-not $InstallerUrl) {
    $remote = (git config --get remote.origin.url) 2>$null
    if ($remote -match 'github\.com[:/](?<repo>[^/]+/[^/]+?)(\.git)?$') {
        $InstallerUrl = "https://github.com/$($Matches.repo)/releases/download/v$version/RealEstateShorts-Setup-$version.exe"
    }
}
if (-not $InstallerUrl) {
    Write-Warning '설치 파일 주소를 알 수 없어 version.json 을 만들지 않았습니다. -InstallerUrl 로 GitHub Releases 의 파일 주소를 지정하세요.'
    return
}
$args2 = @('tools\make_version_json.py', '--installer', $setup, '--url', $InstallerUrl, '--version', $version, '--out', 'dist\version.json')
foreach ($n in $Notes) { $args2 += @('--notes', $n) }
if ($PrivateKey) { $args2 += @('--private-key', $PrivateKey) }
if ($MinVersion) { $args2 += @('--min-version', $MinVersion) }
& $py @args2
if ($LASTEXITCODE -ne 0) { throw 'version.json 생성 실패' }
Write-Host "`n다음 단계: 1) $setup 을 GitHub Releases(v$version)에 올리고  2) dist\version.json 을 업데이트 서버(Cafe24)에 올리세요."
