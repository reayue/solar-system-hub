@echo off
rem SPDX-License-Identifier: MIT
chcp 65001 >nul 2>nul
title 太阳系 - 中枢总入口
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo 未找到 Python 3，请先安装 Python 3 并勾选 Add python.exe to PATH。
  pause
  exit /b 1
)

python "launcher.py" %*
pause
