from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Optional


IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}
OCR_EXTS = IMAGE_EXTS | {".pdf"}


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def ocr_cache_path(base_dir: Path, cfg: dict[str, Any], source: Path) -> Path:
    cache_dir = Path(str(cfg.get("cache_dir") or ".invoice_cache/ocr"))
    if not cache_dir.is_absolute():
        cache_dir = base_dir / cache_dir
    return cache_dir / f"{file_sha256(source)}.json"


def conda_exe(cfg: dict[str, Any]) -> Path:
    return Path(str(cfg.get("conda_exe") or r"D:\Application\Anaconda\Scripts\conda.exe"))


def ocr_env_available(cfg: dict[str, Any]) -> bool:
    conda = conda_exe(cfg)
    env_name = str(cfg.get("env_name") or "invoice_ocr")
    if not conda.exists():
        return False
    try:
        result = subprocess.run(
            [str(conda), "env", "list", "--json"],
            check=False,
            capture_output=True,
            text=True,
            timeout=20,
        )
    except Exception:
        return False
    if result.returncode != 0:
        return False
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return False
    return any(Path(env).name == env_name for env in data.get("envs", []))


def ocr_status(cfg: dict[str, Any]) -> dict[str, Any]:
    conda = conda_exe(cfg)
    env_name = str(cfg.get("env_name") or "invoice_ocr")
    return {
        "enabled": bool(cfg.get("enabled", False)),
        "conda_exe": str(conda),
        "env_name": env_name,
        "conda_exists": conda.exists(),
        "env_available": ocr_env_available(cfg),
    }


def read_cached_ocr(cache_path: Path) -> str:
    if not cache_path.exists():
        return ""
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    except Exception:
        return ""
    return str(data.get("text") or "")


def extract_text_with_ocr(
    source: Path,
    base_dir: Path,
    cfg: dict[str, Any],
    logger: Optional[Any] = None,
) -> str:
    if source.suffix.lower() not in OCR_EXTS:
        return ""

    cache_path = ocr_cache_path(base_dir, cfg, source)
    cached = read_cached_ocr(cache_path)
    if cached:
        return cached

    if not ocr_env_available(cfg):
        if logger:
            logger.info("OCR 环境不可用，跳过 OCR 兜底。")
        return ""

    worker = Path(__file__).resolve().with_name("ocr_worker.py")
    conda = conda_exe(cfg)
    env_name = str(cfg.get("env_name") or "invoice_ocr")
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    result = subprocess.run(
        [str(conda), "run", "-n", env_name, "python", str(worker), str(source), str(cache_path)],
        check=False,
        capture_output=True,
        text=True,
        timeout=int(cfg.get("timeout_seconds", 180)),
    )
    if result.returncode != 0:
        if logger:
            logger.warning(f"OCR worker 失败: {result.stderr.strip() or result.stdout.strip()}")
        return ""
    return read_cached_ocr(cache_path)


if __name__ == "__main__":
    cfg = {
        "enabled": True,
        "conda_exe": r"D:\Application\Anaconda\Scripts\conda.exe",
        "env_name": "invoice_ocr",
    }
    json.dump(ocr_status(cfg), sys.stdout, ensure_ascii=False, indent=2)
