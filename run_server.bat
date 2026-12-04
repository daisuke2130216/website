@echo off
chcp 65001 > nul
rem  chcp 65001: この後の日本語（UTF-8）を正しく読むため、最初に文字コードを切り替える
rem ============================================================
rem  BodyLog を起動する（PC と、Tailscale でつないだスマホから見られる）
rem  ダブルクリックで実行。止めるときはこの画面で Ctrl+C。
rem  PC の起動時に自動で動かすには、このファイルの「ショートカット」を
rem  スタートアップフォルダ（Win+R で shell:startup）に入れる。
rem  ※本体を移すとアプリのフォルダが分からなくなるので、必ずショートカットにする。
rem
rem  - Tailscale のアドレス（100.x.x.x）をこの PC から自動で読み取る
rem  - DJANGO_ALLOWED_HOSTS に、そのアドレス・PC 名・*.ts.net を入れて起動する
rem    （ここにないアドレスで来たアクセスは Django が拒否する）
rem ============================================================
cd /d "%~dp0"

rem Windows にログインした直後は Tailscale の接続が間に合わないことがあるので、
rem アドレスが取れるまで 5 秒おきに最大 12 回（約 60 秒）待つ
set "TS_EXE=tailscale"
if exist "%ProgramFiles%\Tailscale\tailscale.exe" set "TS_EXE=%ProgramFiles%\Tailscale\tailscale.exe"
set "TRY=0"
:wait_tailscale
set "TS_IP="
for /f "usebackq delims=" %%i in (`"%TS_EXE%" ip -4 2^>nul`) do set "TS_IP=%%i"
if defined TS_IP goto start_server
set /a TRY+=1
if %TRY% GEQ 12 goto no_tailscale
echo  Tailscale の接続を待っています... %TRY%/12
timeout /t 5 /nobreak > nul
goto wait_tailscale

:start_server

set "DJANGO_ALLOWED_HOSTS=%TS_IP%,%COMPUTERNAME%,.ts.net,localhost,127.0.0.1"
echo.
echo  PC から開く     : http://127.0.0.1:8000/
echo  スマホから開く  : http://%TS_IP%:8000/
echo  （スマホの Tailscale アプリをオンにしておくこと）
echo.
python manage.py runserver 0.0.0.0:8000
pause
exit /b 0

:no_tailscale
echo.
echo  Tailscale のアドレスを取得できませんでした。
echo  タスクトレイの Tailscale アイコンを右クリックし、接続されているか確認してください。
echo.
pause
exit /b 1
