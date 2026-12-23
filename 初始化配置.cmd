@echo off
title 太阳系 - 初始化配置
cd /d "%~dp0"

if not exist "planets.example.json" (
  echo 找不到 planets.example.json。
  pause
  exit /b 1
)

rem 建示例占位目录（试用完可删）
if not exist "demo" mkdir "demo"
if not exist "demo\万枢殿\策府" mkdir "demo\万枢殿\策府"
if not exist "demo\万枢殿\庙算" mkdir "demo\万枢殿\庙算"
if not exist "demo\织星台" mkdir "demo\织星台"
if not exist "demo\紫微垣\星录" mkdir "demo\紫微垣\星录"
if not exist "demo\太微垣" mkdir "demo\太微垣"
if not exist "demo\天市垣" mkdir "demo\天市垣"
if not exist "demo\观星台" mkdir "demo\观星台"
if not exist "demo\归墟" mkdir "demo\归墟"
if not exist "demo\鸿蒙" mkdir "demo\鸿蒙"

if exist "planets.json" (
  echo planets.json 已存在，冻结不动。
  pause
  exit /b 0
)
copy "planets.example.json" "planets.json" >nul
echo 已从示例生成 planets.json，请编辑里面的路径后再启动。
pause
