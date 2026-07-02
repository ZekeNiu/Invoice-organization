# Invoice Organization

Local invoice organizer for downloading QQ Mail invoice attachments, classifying invoice files, and arranging reimbursement folders.

## Privacy

This repository is intended to contain source code only. Real invoice files, logs, runtime state, local previews, run manifests, OCR cache, and `config.json` are ignored by git.

Create your local configuration by copying `config.example.json` to `config.json`, then fill in your local folder and email address. Keep the QQ Mail IMAP authorization code in the Windows user environment variable named by `auth_code_env`.

## Current Commands

```powershell
python organize.py --dry-run
python organize.py --preview-json previews/latest.json
python organize.py --execute previews/latest.json
python organize.py --rollback organize_runs/run_YYYYMMDD_HHMMSS.json
python -m unittest
```

The batch launcher `run_organize.bat` is the command-line automatic organizer. It checks the QQ Mail authorization code and may ask for it only when `QQ_MAIL_AUTH_CODE` is missing from the Windows user environment.

## GUI

Run `setup_gui_env.bat` once to create the independent Anaconda environment `invoice_gui`.

Then run `run_gui.bat` to open the local browser-based review UI at `http://localhost:8501`. The GUI launcher uses only the `invoice_gui` environment and does not ask for the QQ Mail authorization code. If a browser does not open automatically, visit `http://localhost:8501` manually.

The GUI scans local loose invoices and `待确认`, lets you edit target folders and names, executes confirmed moves, and can roll back a recorded run. Email access should only happen from explicit scan/preview actions, not from starting the GUI itself.

Use the launchers for different jobs:

- `run_gui.bat`: browser review UI.
- `run_organize.bat`: command-line automatic organizer; can check QQ Mail.
- `setup_auth_code.bat`: one-time QQ Mail IMAP authorization-code setup.

## OCR

OCR is optional and disabled by default. It is intentionally separate from the GUI environment. If you need OCR fallback for scanned PDFs or image invoices, run `setup_ocr_env.bat` to create an Anaconda environment named `invoice_ocr`, then enable OCR in your local `config.json`.
