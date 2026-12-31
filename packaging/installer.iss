; Inno Setup 6 설치 스크립트. packaging/build.ps1 이 컴파일한다 (/DAppVersion=x.y.z 를 넘긴다).
; - 관리자 권한 없이 현재 사용자 폴더(%LOCALAPPDATA%\Programs\RealEstateShorts)에 설치한다.
; - 제거해도 사용자 데이터(%APPDATA%\real-estate: 매물·사진·DB·.env)는 지우지 않는다.
; - 런처는 이름 있는 뮤텍스를 만들지 않으므로(데이터 폴더 파일 잠금 사용) AppMutex 는 쓰지 않는다. 실행 중이면 CloseApplications 가 닫는다.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\RealEstateShorts"
#endif
#define AppName "부동산 매물 쇼츠 제작기"
#define AppExe "RealEstateShorts.exe"

[Setup]
AppId={{2F273A6A-E9DB-42ED-93D6-D62D55F04D07}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
VersionInfoVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\RealEstateShorts
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=RealEstateShorts-Setup-{#AppVersion}
SetupIconFile=..\build\app.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=yes

[Languages]
; Korean.isl 은 Inno Setup 기본 설치에 없을 수 있다 (비공식 번역). 없으면 packaging\Korean.isl 로 두거나 영어 화면으로 만든다.
#if FileExists(CompilerPath + "Languages\Korean.isl")
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
#elif FileExists(CompilerPath + "Languages\Unofficial\Korean.isl")
Name: "korean"; MessagesFile: "compiler:Languages\Unofficial\Korean.isl"
#elif FileExists(SourcePath + "Korean.isl")
Name: "korean"; MessagesFile: "Korean.isl"
#else
  #pragma warning "Korean.isl 을 찾지 못해 영어 설치 화면으로 만듭니다 (packaging\Korean.isl 에 두면 한국어가 됩니다)."
Name: "english"; MessagesFile: "compiler:Default.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "바탕 화면에 바로 가기 만들기"; GroupDescription: "추가 작업:"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
; 직접 설치할 때는 ‘지금 실행’ 확인란, 업데이트(/SILENT)로 설치할 때는 설치 뒤 자동으로 다시 시작한다
Filename: "{app}\{#AppExe}"; Description: "{#AppName} 지금 실행"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#AppExe}"; Flags: nowait; Check: WizardSilent
