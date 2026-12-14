@echo off
rem Build VoiceAssistantServer.exe with the C# compiler that ships with Windows (.NET Framework 4.x).
rem Nothing needs to be installed. Output: server\app\bin\VoiceAssistantServer.exe
setlocal
cd /d "%~dp0"
set CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe
if not exist "%CSC%" (
  echo csc.exe not found: %CSC%
  exit /b 1
)
if not exist bin mkdir bin
"%CSC%" /nologo /codepage:65001 /target:winexe /optimize+ /warn:4 ^
  /out:bin\VoiceAssistantServer.exe ^
  /r:System.Windows.Forms.dll /r:System.Drawing.dll ^
  /resource:..\docker-compose.yml,docker-compose.yml ^
  /resource:..\asr\Dockerfile,asr.Dockerfile ^
  /resource:..\asr\app.py,asr.app.py ^
  /resource:..\setup-docker.sh,setup-docker.sh ^
  Wsl.cs Tray.cs Setup.cs
exit /b %ERRORLEVEL%
