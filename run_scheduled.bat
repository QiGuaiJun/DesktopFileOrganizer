@echo off
chcp 65001 >nul
rem DesktopFileOrganizer scheduled runner (daily 17:00)
"C:\Users\Administrator\AppData\Local\Programs\Python\Python312\python.exe" "D:\ProjectDevelopment\DesktopFileOrganizer\organizer.py" --scheduled
