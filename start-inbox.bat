@echo off
rem 双击即可启动收件箱；配合「任务计划程序 → 登录时」可开机自动跑
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" inbox.py
) else (
    python inbox.py
)
