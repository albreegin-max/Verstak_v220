@echo off
rem Сборка Verstak.exe (Windows 10/11, 64-bit). Запускать из папки проекта.
python -m venv .venv
call .venv\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements.txt
python -m pytest -q tests || goto :error
python tools\make_samples.py
pyinstaller --noconfirm --windowed --name Verstak --icon assets\Verstak.ico --collect-submodules reportlab --add-data "catnesting/cam/posts;catnesting/cam/posts" --add-data "catnesting/fonts;catnesting/fonts" main.py
echo.
echo Готово: dist\Verstak\Verstak.exe
goto :eof
:error
echo Тесты не прошли, сборка остановлена.
exit /b 1
