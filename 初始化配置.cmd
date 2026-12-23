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
if not exist "demo\工作台\记录" mkdir "demo\工作台\记录"
if not exist "demo\工作台\规划" mkdir "demo\工作台\规划"
if not exist "demo\服务" mkdir "demo\服务"
if not exist "demo\知识库" mkdir "demo\知识库"
if not exist "demo\未点亮" mkdir "demo\未点亮"

if exist "planets.json" (
  echo planets.json 已存在，冻结不动。
  pause
  exit /b 0
)
copy "planets.example.json" "planets.json" >nul
echo 已从示例生成 planets.json，请编辑里面的路径后再启动。
pause
