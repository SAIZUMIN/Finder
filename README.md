# Finder

Local, offline Spotlight-style file search assistant for Windows 11 (CPU-only, low RAM).

## Architecture

```mermaid
flowchart LR
    HK["Global Hotkeys (pynput)"] --> UI["Popup UI (Tkinter)"]
    Voice["Voice (sounddevice + faster-whisper)"] --> Parser["Query Parser (dateparser)"]
    UI --> Parser
    Parser -->|"name / kind / date / folder"| Search["SQLite Search (LIKE)"]
    Parser -->|"about <phrase>"| FTS["SQLite FTS5 (bm25)"]
    Parser -->|"photo of <desc>"| CLIP["CLIP Vector Search (fastembed + numpy)"]
    Watcher["Live Watcher (watchdog)"] --> DB["finder.db"]
    Worker["Background Worker (idle RAM unload)"] --> DB
```

## Quick Start

```powershell
.\venv\Scripts\python.exe -m finder.main scan
.\venv\Scripts\python.exe -m finder.main search system.pdf
.\venv\Scripts\python.exe -m finder.main ui
```

- **Text search hotkey**: `Ctrl+Alt+T`
- **Voice search hotkey**: `Ctrl+Alt+V`
- **Open file**: `Enter` or double-click
- **Reveal in Explorer**: `Ctrl+Enter`

## Packaging (PyInstaller) & Startup

```powershell
.\venv\Scripts\pip.exe install pyinstaller
.\venv\Scripts\pyinstaller.exe --noconsole --onefile --name Finder finder\main.py
```

Copy a shortcut of `dist\Finder.exe` into `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup` to launch on login.

## Offline Verification (Windows Firewall)

Run in an elevated PowerShell prompt to block all outbound traffic for `Finder.exe`:

```powershell
New-NetFirewallRule -DisplayName "Finder Offline Proof" -Direction Outbound -Program "$PWD\dist\Finder.exe" -Action Block
```
