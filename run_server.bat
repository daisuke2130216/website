@echo off
chcp 65001 > nul
rem  chcp 65001: この後の日本語（UTF-8）を正しく読むため、最初に文字コードを切り替える
rem ============================================================
rem  BodyLog を起動する（PC と、Tailscale でつないだスマホから見られる）
rem  ダブルクリックで実行。止めるときはこの画面で Ctrl+C。
rem
rem  - Tailscale のアドレス（100.x.x.x）をこの PC から自動で読み取る
rem  - DJANGO_ALLOWED_HOSTS に、そのアドレス・PC 名・*.ts.net を入れて起動する
rem    （ここにないアドレスで来たアクセスは Django が拒否する）
rem ============================================================
cd /d "%~dp0"

set "TS_IP="
for /f "usebackq delims=" %%i in (`tailscale ip -4 2^>nul`) do set "TS_IP=%%i"
if not defined TS_IP if exist "%ProgramFiles%\Tailscale\tailscale.exe" (
  for /f "usebackq delims=" %%i in (`"%ProgramFiles%\Tailscale\tailscale.exe" ip -4 2^>nul`) do set "TS_IP=%%i"
)
if not defined TS_IP goto no_tailscale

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
