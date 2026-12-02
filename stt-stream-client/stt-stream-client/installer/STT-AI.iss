[Setup]
; 업데이트 인식을 위해 기존 AppId는 절대 변경하지 않는다.
AppId={{8B865BA1-78A1-4C41-A41C-43A31E93C4B7}
AppName=STT AI 상담분석
AppVersion=1.2.0
AppPublisher=한우물

; 기존 설치 경로 유지
DefaultDirName={autopf}\STT AI
DefaultGroupName=STT AI

OutputDir=output
OutputBaseFilename=STT-AI-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=admin
UninstallDisplayName=STT AI 상담분석

; 업데이트 설치 시 기존 설치 위치를 사용
UsePreviousAppDir=yes
UsePreviousGroup=yes
UsePreviousTasks=yes

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
; 최초 설치 시 기본 체크.
; 이후 업데이트에서는 이전 선택 상태를 유지한다.
Name: "desktopicon"; Description: "바탕 화면에 바로가기 만들기"; GroupDescription: "추가 작업:"; Flags: checkedonce

[Files]
Source: "..\dist\STT-AI\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\STT AI 상담분석"; Filename: "{app}\STT-AI.exe"
Name: "{autodesktop}\STT AI 상담분석"; Filename: "{app}\STT-AI.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\STT-AI.exe"; Description: "STT AI 상담분석 실행"; Flags: nowait postinstall skipifsilent
