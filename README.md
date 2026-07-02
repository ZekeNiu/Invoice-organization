# Invoice Organization

Local invoice organizer for downloading QQ Mail invoice attachments, classifying invoice files, and arranging reimbursement folders.

## Privacy

This repository is intended to contain source code only. Real invoice files, logs, runtime state, local previews, run manifests, OCR cache, and `config.json` are ignored by git.

Create your local configuration by copying `config.example.json` to `config.json`, then fill in your local folder and email address. Keep the QQ Mail IMAP authorization code in the Windows user environment variable named by `auth_code_env`.

## Current Commands

```powershell
python organize.py --dry-run
python -m unittest
```

The batch launcher `run_organize.bat` checks the QQ Mail authorization code and runs the organizer.
