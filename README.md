<div align="center">
  <img src="finder/icon.png" alt="Finder Logo" width="88" />
  <h1>Finder</h1>
  <p><strong>Instant, 100% offline Spotlight-style file, content, photo &amp; voice search for Windows 11.</strong></p>
  <p>
    <a href="#features">Features</a> •
    <a href="#system-design--architecture">System Design</a> •
    <a href="#quick-start">Quick Start</a> •
    <a href="#keyboard--mouse-shortcuts">Shortcuts</a> •
    <a href="#testing">Testing</a> •
    <a href="#startup-on-windows-login">Startup</a> •
    <a href="#offline-verification-windows-firewall">Offline Proof</a>
  </p>
</div>

---

## Features

- **Instant Search (`Ctrl+Alt+T`):** Debounced search-as-you-type with typo/fuzzy tolerance and smart ranking by how often you open each file.
- **Natural-Language Queries:**
  - By kind: `picture`, `pdf`, `document`, `spreadsheet`, `video`, `audio`, `text`, `app`
  - By relative or exact date: `today`, `yesterday`, `last week`, `last month`, `3 days ago`, `nov 18 2026`, `last november 18 2026`, `2026-11-18`, `from nov 18 2025`, `since nov 18 2025`
  - By folder: `in downloads`, `in documents`
  - By file contents (`.pdf`, `.docx`, `.txt`): `about <phrase>` (SQLite FTS5 + BM25)
  - By image content (`.jpg`, `.png`, `.webp`, `.heic`): `photo of <description>` (local CLIP embeddings)
  - History, stats & rescan: `recent`, `stat`, `/scan`
- **Voice Search (`Ctrl+Alt+V`):** Offline speech-to-text via `sounddevice` + `faster-whisper`.
- **Quick Tools in the Bar:**
  - **Calculator:** `= 245 * 18`, `2 + 3 x 4 - 1`, `= sqrt(144) + 5` (click or `Enter` to copy)
  - **Unit Converter:** `5 km to miles`, `100 c to f`, `2 gb to mb`
  - **Clipboard History:** `/clip` or `/clip <filter>`
- **Rich Preview Pane:** Shows thumbnails for images, page 1 of `.pdf` files, and text snippets for `.docx` and code/text files.
- **Multi-File Drag-and-Drop & Clipboard:**
  - `Ctrl+Click` / `Shift+Click` to select multiple files and drag them directly into chats, browsers, or Explorer.
  - `Ctrl+C` copies selected file(s) to the Windows clipboard; `Ctrl+Shift+C` copies the path.
- **Right-Click Context Menu & Multi-Open:** `Open`, `Open with...`, `Reveal in Explorer`, `Copy file`, `Copy path`, `Rename`, and `Move to Recycle Bin`. Opening or revealing files keeps Finder open so you can work with multiple files in one search.
- **Nested Folder Browsing:** Click folder pills or double-click a folder to browse inside, with a `← Back` button (`Alt+Left`).
- **Quick Filters & Pinned Searches:** One-click `Images`, `PDFs`, `Docs`, `Today`, `Recent` pills, `★` to pin searches persistently in `config.json` (click a pin twice to unpin), and `ArrowUp` on an empty bar for query history.
- **Floating Icon (FAB) Mode:** Click `−` (or double-click the magnifying-glass icon in the search bar) to shrink Finder into a draggable `48×48` floating icon; click it to expand back.
- **Live Watcher & Background Indexer:** Automatically watches configured folders, extracts text & image embeddings in the background, and lets you manage folders/excludes (with path auto-suggest), pause indexing, or reindex from **Settings (`⚙`)** or the system tray.

## System Design & Architecture

```mermaid
flowchart LR
    HK["Win32 RegisterHotKey (Ctrl+Alt+T / V)"] --> UI["Popup UI (pywebview + HTML/JS)"]
    Tray["System Tray (pystray) & Single-Instance Wake"] --> UI
    Voice["Voice (sounddevice + faster-whisper)"] --> Parser["Query Parser (lazy dateparser)"]
    UI --> Parser
    UI --> Tools["Calc / Unit Converter / Clipboard History"]
    UI --> Shell["OLE Multi-DnD / Clipboard / Context Menu"]
    Parser -->|"name / kind / date range / folder"| Search["SQLite Search (Fuzzy + Open Frequency)"]
    Parser -->|"about <phrase>"| FTS["SQLite FTS5 (BM25)"]
    Parser -->|"photo of <desc>"| CLIP["CLIP Vector Search (lazy fastembed + numpy)"]
    Search --> DB["finder.db (SQLite WAL)"]
    FTS --> DB
    CLIP --> DB
    Watcher["Live Watcher (watchdog, +2s deferred)"] --> DB
    Worker["Background Worker (Text + Image Indexing, +2s deferred)"] --> DB
```

## Quick Start

```powershell
# 1. Index your configured folders
.\venv\Scripts\python.exe -m finder.main scan

# 2. Optional CLI search
.\venv\Scripts\python.exe -m finder.main search system.pdf

# 3. Launch Finder UI (background window, tray icon, and global hotkeys)
.\venv\Scripts\pythonw.exe -m finder.main ui

# Or start silently in the system tray (used at Windows login)
.\venv\Scripts\pythonw.exe -m finder.main ui --hidden
```

> Running `.\venv\Scripts\pythonw.exe -m finder.main` without arguments also launches `ui`. Unhandled background errors are logged to `finder.log`.

## Keyboard & Mouse Shortcuts

| Action | Shortcut |
| --- | --- |
| Open / focus Finder | `Ctrl+Alt+T` |
| Voice search | `Ctrl+Alt+V` |
| Open file / enter folder | `Enter` or double-click |
| Reveal in Explorer | `Ctrl+Enter` |
| Copy file(s) / copy path | `Ctrl+C` / `Ctrl+Shift+C` |
| Folder Back | `Alt+Left` |
| Float as icon (FAB) | Click `−` or double-click search icon |
| Hide to system tray | `Esc` or `×` |

## Testing

```powershell
.\venv\Scripts\pytest.exe -q
```

## Startup on Windows Login

Register a **Task Scheduler** task (starts immediately at sign-in without Windows' `Startup` folder delay):

```powershell
$act = New-ScheduledTaskAction -Execute "$PWD\venv\Scripts\pythonw.exe" -Argument "-m finder.main ui --hidden" -WorkingDirectory "$PWD"
$trg = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$set = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Days 0)
Register-ScheduledTask -TaskName "FinderStartup" -Action $act -Trigger $trg -Settings $set -Force
```

## Offline Verification (Windows Firewall)

Run in an elevated PowerShell prompt if you package `Finder.exe` with PyInstaller and want to enforce zero outbound traffic:

```powershell
New-NetFirewallRule -DisplayName "Finder Offline Proof" -Direction Outbound -Program "$PWD\dist\Finder.exe" -Action Block
```
