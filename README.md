# Secure File Transfer Monitoring System

Watches folders, USB drives, network shares and cloud-synced folders on your PC. It records every copy, move, upload, download, edit and delete, checks each file's hash before and after, and raises an alert when a sensitive file goes somewhere it should not.

**[Open the live demo](https://rudra-patel-cs.github.io/File-Transfer-Monitor-System/)**. It shows recorded activity, so there is nothing to install.

![Map of where files went, with red lines for the ones to check](docs/evidence/screenshots/01-map.png)

## Use it on Windows

1. **[Download FileTransferMonitor.exe](https://github.com/Rudra-Patel-CS/File-Transfer-Monitor-System/releases/latest/download/FileTransferMonitor.exe)**. Nothing else has to be installed.
2. Double-click it. The first start can take a few seconds, then the dashboard opens in your browser.
3. Keep the small window open or minimized. Closing it stops the monitor.

The file is not signed, so Windows may say it protected your PC. If you downloaded it from the link above and trust it, choose **More info**, then **Run anyway**. On a Windows 11 PC with Smart App Control turned on, unsigned programs are blocked and there is no such button. Use the source code there instead.

History and settings are kept in `%LOCALAPPDATA%\FileTransferMonitor`, so they survive restarts and new versions. To remove the program, delete the file and that folder.

## Run it from the source code

1. Install [Python 3.10 or newer](https://www.python.org/downloads/) and tick **Add python.exe to PATH**.
2. Get the code:
   ```
   git clone https://github.com/Rudra-Patel-CS/File-Transfer-Monitor-System.git
   cd File-Transfer-Monitor-System
   ```
3. Double-click `start.bat`. The first start installs the packages, then the dashboard opens at http://127.0.0.1:8765. This version keeps its history in the `data` folder next to it.

On Linux or macOS run `./start.sh`.

## Set it up

The first screen walks you through it:

1. **See it work first**: press **Start a practice run**. The program copies a made-up file to a pretend USB drive and shows you the alert. Your own files are not touched.
2. **Choose a folder to watch**, and tick **Everything in it is sensitive** if it is. USB drives, mapped network drives and cloud folders are added by themselves.
3. **Say which files are sensitive** and where they may go, under **Set up > Rules**.
4. If you want the AI assistant, open **Set up > Settings** and paste your own Groq API key from [console.groq.com/keys](https://console.groq.com/keys). Everything else works without it.

Then copy a sensitive file to a USB drive. The alert appears within a few seconds.

## What it does

| Area | Features |
|---|---|
| Map | Shows your folders, drives and cloud folders, with lines for where files went. Red lines need a check. **Replay what happened** moves each file across the map step by step |
| Guidance | Each alert says what happened, why it matters and what to do. A six-step tour and a help page explain the rest |
| File route | Every recorded place a file and its copies went to |
| Simple or detailed | The simple view uses plain words. The detailed view adds hashes, users, programs and rules |
| Logging | Copy, move, rename, upload, download, create, change, delete and open events, with time, source, destination, user and process |
| Sensitive files | By folder, file or name pattern. Copies stay marked as sensitive even after they are renamed |
| Authorization | Approved destinations, trusted programs and authorized users |
| Outbound detection | USB drives, network shares, and OneDrive, Google Drive, Dropbox, iCloud, Box and MEGA folders |
| Integrity | SHA-256 and MD5 before and after each transfer, recorded baselines, and checks on demand |
| Alerts | Four severity levels, merged when they repeat, plus bulk copy, mass delete and mass change detection |
| Audit log | Each record is sealed with the hash of the one before it, so later edits can be detected |
| Reports | PDF, HTML, CSV and JSON |
| AI (optional) | Explains alerts, answers questions about the logs, writes report summaries and suggests name patterns |

## How it knows

Windows only reports that a file was created, changed, deleted or renamed. It does not report copies. The monitor keeps a hash of every watched file, so when a new file has the same content as a known one, it is a copy. If the original vanished at the same time, it is a move. Every event says how it was identified.

## What it cannot see

- **Uploads made inside a web page.** They show only as a sensitive file being opened by the browser.
- **The process, when it lets go of a file too quickly.** The process is then left blank and the user is assumed to be the person logged in.
- **Files outside the monitored locations.** A sensitive file moved there appears as deleted.
- **What happens while the monitor is closed.** Changed and missing files are found at the next start, without a user or process.
- **Very large files.** Files above 2 GB are logged but not hashed. You can change the limit in Rules.

The audit log shows that it was edited, but it cannot stop someone with full access to the PC from rewriting all of it. Keep the latest fingerprint from the File checks page somewhere else if that matters.

## Your Groq key and your data

The key is kept in Windows Credential Manager. Without a credential store it stays in memory until the app closes. It is never written to a file or a log. When you use an AI feature, file names, paths and event details are sent to Groq. File contents never are, and user names are hidden unless you turn that off.

The dashboard answers only on your own PC, and other websites cannot use it.

## Try it with practice files

With the monitor running, open a second window in this folder:

```
.venv\Scripts\python tools\exercise.py
```

It creates a `MonitorPractice` folder in your home folder, does real copies, moves, edits and deletes there, and prints what the monitor caught. Three practice folders stand in for a USB drive, a share and a cloud folder.

## The demo site

GitHub Pages serves the `docs` folder. The demo uses the same dashboard files as the program. After changing `ftms/web` or `docs/evidence`, rebuild it:

```
.venv\Scripts\python tools\build_demo.py
```

## Tests

```
.venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest
```

The tests do real file operations. GitHub runs them on Windows and Linux for every change.

## Make the Windows program

GitHub builds `FileTransferMonitor.exe` for every change and uses it like a new user would, without Python on its path. To publish a new download, raise the version in `ftms/__init__.py` and push to `main`. To build it yourself:

```
.venv\Scripts\python -m pip install pyinstaller pillow
.venv\Scripts\python -m PyInstaller packaging/app.spec
```

## Project documents

- [Documentation (Word)](docs/Project-Documentation.docx) and [PDF](docs/Project-Documentation.pdf)
- [Presentation](docs/Presentation.pptx)
- [Architecture](docs/diagrams/architecture.png) and [flowchart](docs/diagrams/flowchart.png), with `.drawio` files you can edit
- [Evidence](docs/evidence): sample audit report recorded on Windows, and screenshots of the dashboard showing that recording
