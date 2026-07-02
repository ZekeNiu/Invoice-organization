#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
报销文件自动整理工具 v5.2 - 方案B

核心设计：
1. 从 QQ 邮箱读取新发票附件，只处理启用后的新邮件；首次运行默认跳过历史邮件。
2. 安全解压 ZIP，只提取 PDF/OFD/ZIP，防止路径穿越和异常大文件。
3. 本地一级文件夹内的散落发票自动归类到二级文件夹。
4. 增加“待确认”和“原始压缩包”两个管理目录。
5. 授权码默认从 Windows 用户环境变量读取，不再写入 config.json。
6. 使用 SHA-256 记录已归档文件，降低重复材料混入风险。

入口：run_organize.bat
配置：config.json
状态：organize_state.json
日志：organize_log.txt
"""

from __future__ import annotations

import email
from email.header import decode_header
from email import policy
import email.utils
import argparse
import getpass
import hashlib
import html
import imaplib
import json
import logging
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import socket
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Optional
import zipfile

def configure_stdio_for_windows() -> None:
    """Make Chinese log output more reliable when launched from .bat on Windows."""
    if os.name != "nt":
        return
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


configure_stdio_for_windows()


socket.setdefaulttimeout(20)

SCRIPT_DIR = Path(__file__).resolve().parent
CONFIG_PATH = SCRIPT_DIR / "config.json"

DEFAULT_CONFIG: dict[str, Any] = {
    "base_dir": r"D:\OneDrive\工作\言鼎\报销",
    "email": "",
    "auth_code_env": "QQ_MAIL_AUTH_CODE",
    "imap_server": "imap.qq.com",
    "imap_port": 993,
    "search_mailbox": "INBOX",
    "skip_history_on_first_run": True,
    "mark_processed_emails_as_read": True,
    "max_scan_new_messages": 200,
    "max_invoice_emails_per_run": 50,
    "tracking_state_file": "organize_state.json",
    "log_file": "organize_log.txt",
    "exclude_folders": ["过往发票"],
    "sub_folders": [
        "交通/高铁", "交通/机票", "交通/打车", "交通/租车", "交通/停车",
        "交通/加油充电", "交通/货运", "住宿", "快递", "餐饮", "办公物料", "其他"
    ],
    "management_folders": ["待确认", "原始压缩包"],
    "move_unreadable_to_pending": True,
    "ocr": {
        "enabled": False,
        "conda_exe": r"D:\Application\Anaconda\Scripts\conda.exe",
        "env_name": "invoice_ocr",
        "cache_dir": ".invoice_cache/ocr"
    },
    "zip": {
        "max_files": 200,
        "max_single_file_mb": 50,
        "max_total_mb": 300,
        "max_depth": 2
    },
    "classification": {
        "confidence_threshold": 5,
        "filename_weight": 6,
        "content_weight": 3,
        "strong_content_weight": 6,
        "categories": {
            "高铁": {
                "label": "高铁",
                "folder": "交通/高铁",
                "filename_keywords": ["高铁", "火车票", "火车", "铁路", "动车", "车票", "二等座", "一等座", "商务座", "改签", "退票", "12306"],
                "strong_keywords": ["中国铁路", "铁路电子客票", "铁路", "12306", "乘车日期", "二等座", "一等座", "商务座", "列车", "车次"],
                "content_keywords": ["火车", "动车", "高铁", "客票", "改签", "退票", "出发站", "到达站"]
            },
            "机票": {
                "label": "机票",
                "folder": "交通/机票",
                "filename_keywords": ["机票", "飞机票", "航空", "航班", "机场", "民航", "MU", "CA", "CZ", "HU", "SC", "MF", "ZH", "3U"],
                "strong_keywords": ["国内航空", "航空旅客运输", "航班号", "航段", "客票号", "民航发展基金", "机场建设费", "燃油附加费", "中国东方航空", "中国国际航空", "南方航空", "海南航空"],
                "content_keywords": ["航空", "飞机", "航班", "机场", "旅客运输服务", "客票", "登机"]
            },
            "打车": {
                "label": "打车",
                "folder": "交通/打车",
                "filename_keywords": ["打车", "出租车", "滴滴", "高德", "网约车", "出行", "曹操", "的士", "T3", "花小猪"],
                "strong_keywords": ["出租汽车", "出租车", "网约车", "滴滴出行", "高德打车", "T3出行", "曹操出行", "花小猪", "客运服务", "行程单"],
                "content_keywords": ["打车", "的士", "出行服务", "用车", "上车", "下车"]
            },
            "租车": {
                "label": "租车",
                "folder": "交通/租车",
                "filename_keywords": ["租车", "一嗨", "神州租车", "携程租车", "别克GL8", "GL8"],
                "strong_keywords": ["汽车租赁", "租车服务", "一嗨租车", "神州租车", "车辆租赁"],
                "content_keywords": ["租车", "取车", "还车", "租赁"]
            },
            "停车": {
                "label": "停车",
                "folder": "交通/停车",
                "filename_keywords": ["停车", "停车费", "停车场"],
                "strong_keywords": ["停车服务", "停车费", "停车场"],
                "content_keywords": ["停车", "停车费", "车场"]
            },
            "加油充电": {
                "label": "加油充电",
                "folder": "交通/加油充电",
                "filename_keywords": ["加油", "油费", "汽油", "柴油", "95号", "92号", "充电", "云快充", "特来电", "星星充电"],
                "strong_keywords": ["成品油", "汽油", "柴油", "充电服务", "云快充", "特来电", "星星充电", "电动汽车充电"],
                "content_keywords": ["加油", "油费", "燃油", "充电", "充电服务"]
            },
            "货运": {
                "label": "货运",
                "folder": "交通/货运",
                "filename_keywords": ["货拉拉", "货运", "搬运", "运费", "货车"],
                "strong_keywords": ["货拉拉", "货物运输", "货运服务", "道路货物运输", "搬运服务"],
                "content_keywords": ["货拉拉", "货运", "搬运", "运费"]
            },
            "住宿": {
                "label": "住宿",
                "folder": "住宿",
                "filename_keywords": ["住宿", "酒店", "宾馆", "旅馆", "民宿", "房费"],
                "strong_keywords": ["住宿服务", "住宿费", "酒店", "宾馆", "房费", "客房"],
                "content_keywords": ["旅馆", "民宿", "入住", "离店", "住宿"]
            },
            "快递": {
                "label": "快递",
                "folder": "快递",
                "filename_keywords": ["快递", "顺丰", "中通", "圆通", "申通", "韵达", "EMS", "邮政", "京东物流", "京东快递", "德邦", "极兔", "闪送"],
                "strong_keywords": ["快递服务", "寄递服务", "邮政服务", "顺丰", "中通", "圆通", "申通", "韵达", "EMS", "邮政", "京东物流", "德邦", "极兔", "闪送"],
                "content_keywords": ["快递", "寄递", "寄件", "物流", "运单"]
            },
            "餐饮": {
                "label": "餐饮",
                "folder": "餐饮",
                "filename_keywords": ["餐饮", "饭", "餐费", "吃饭", "外卖", "美团", "饿了么"],
                "strong_keywords": ["餐饮服务", "餐费", "餐饮费", "餐厅", "饭店"],
                "content_keywords": ["餐饮", "餐费", "用餐", "饭店"]
            },
            "办公物料": {
                "label": "办公物料",
                "folder": "办公物料",
                "filename_keywords": ["办公", "物料", "百货", "耗材", "打印", "纸", "木架", "器材"],
                "strong_keywords": ["办公用品", "办公服务", "文具", "日用百货", "耗材", "材料费"],
                "content_keywords": ["办公", "物料", "耗材", "百货", "器材"]
            }
        }
    },
    "cities": [
        "北京", "上海", "广州", "深圳", "天津", "重庆", "杭州", "南京", "武汉", "成都", "西安", "郑州",
        "济南", "青岛", "大连", "沈阳", "哈尔滨", "长春", "长沙", "南昌", "合肥", "福州", "厦门", "南宁",
        "贵阳", "昆明", "拉萨", "兰州", "西宁", "银川", "乌鲁木齐", "呼和浩特", "石家庄", "太原",
        "苏州", "无锡", "常州", "徐州", "南通", "温州", "宁波", "绍兴", "嘉兴", "金华", "台州", "泉州",
        "东莞", "佛山", "珠海", "惠州", "中山", "安阳", "信阳", "包头", "体职院"
    ]
}

INVOICE_EXTS = {".ofd", ".pdf", ".xml", ".zip"}
TEXT_INVOICE_EXTS = {".ofd", ".pdf", ".xml"}
CONTROL_FILES = {
    "config.json", "organize.py", "run_organize.bat", "setup_auth_code.bat",
    "organize_state.json", "organize_state.json.tmp", "organize_log.txt",
    "last_uid.txt", "auto_organize.ps1"
}
WINDOWS_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def folder_top_name(folder: str) -> str:
    folder = str(folder or "").replace("\\", "/").strip("/")
    return folder.split("/", 1)[0] if folder else ""


def safe_folder_parts(folder: str) -> list[str]:
    parts = []
    for raw in str(folder or "").replace("\\", "/").split("/"):
        part = sanitize_filename(raw.strip())
        if part and part not in {".", ".."}:
            parts.append(part)
    return parts or ["其他"]


def folder_path(parent: Path, folder: str) -> Path:
    path = parent
    for part in safe_folder_parts(folder):
        path = path / part
    return path


@dataclass
class FileAnalysis:
    category: str = "其他"
    folder: str = "其他"
    score: int = 0
    confidence: str = "低"
    text: str = ""
    dates: list[str] = field(default_factory=list)
    service_dates: list[str] = field(default_factory=list)
    invoice_dates: list[str] = field(default_factory=list)
    other_dates: list[str] = field(default_factory=list)
    cities: list[str] = field(default_factory=list)
    detail: str = ""
    scores: dict[str, int] = field(default_factory=dict)
    invoice_fields: dict[str, str] = field(default_factory=dict)
    invoice_key: str = ""
    pending_reasons: list[str] = field(default_factory=list)


@dataclass
class ClassificationResult:
    category: str
    folder: str
    score: int
    confidence: str
    scores: dict[str, int] = field(default_factory=dict)


@dataclass
class DateEvidence:
    service_dates: list[str] = field(default_factory=list)
    invoice_dates: list[str] = field(default_factory=list)
    other_dates: list[str] = field(default_factory=list)


@dataclass
class PlanItem:
    id: str
    action: str
    source_path: str
    project_dir: str
    target_folder: str
    target_name: str
    target_path: str
    category: str
    confidence: str
    score: int
    business_date: str = ""
    invoice_date: str = ""
    cities: list[str] = field(default_factory=list)
    amount: str = ""
    invoice_number: str = ""
    invoice_key: str = ""
    duplicate: bool = False
    reasons: list[str] = field(default_factory=list)
    selected: bool = True


@dataclass
class App:
    cfg: dict[str, Any]
    base_dir: Path
    state_path: Path
    log_path: Path
    state: dict[str, Any]
    logger: logging.Logger
    dry_run: bool = False
    pdf_notice_printed: bool = False

    @property
    def sub_folders(self) -> list[str]:
        return list(self.cfg.get("sub_folders", DEFAULT_CONFIG["sub_folders"]))

    @property
    def management_folders(self) -> list[str]:
        return list(self.cfg.get("management_folders", DEFAULT_CONFIG["management_folders"]))

    @property
    def all_standard_folders(self) -> set[str]:
        top_names = {folder_top_name(x) for x in self.sub_folders}
        return top_names | set(self.management_folders)

    @property
    def exclude_folders(self) -> set[str]:
        return set(self.cfg.get("exclude_folders", [])) | set(self.management_folders)


# ============================================================
# 配置、日志、状态
# ============================================================

def deep_merge(default: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    result: dict[str, Any] = dict(default)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = value
    return result


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(json.dumps(DEFAULT_CONFIG, ensure_ascii=False, indent=4), encoding="utf-8")
        print(f"未找到 config.json，已生成默认配置：{CONFIG_PATH}")
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        user_cfg = json.load(f)
    return deep_merge(DEFAULT_CONFIG, user_cfg)


def setup_logging(log_path: Path) -> logging.Logger:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("invoice_organizer")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    formatter = logging.Formatter(
        "%(asctime)s  %(levelname)s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    file_handler = logging.FileHandler(log_path, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    stream_handler = logging.StreamHandler(sys.stdout)
    stream_handler.setFormatter(formatter)
    logger.addHandler(stream_handler)

    return logger


def load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.exists():
        return {"version": 2, "mail": {}, "hashes": {}, "messages": {}}
    try:
        with open(state_path, "r", encoding="utf-8") as f:
            state = json.load(f)
    except Exception:
        backup = state_path.with_suffix(".broken.json")
        try:
            shutil.copy2(state_path, backup)
        except Exception:
            pass
        return {"version": 2, "mail": {}, "hashes": {}, "messages": {}}
    state.setdefault("version", 2)
    state.setdefault("mail", {})
    state.setdefault("hashes", {})
    state.setdefault("messages", {})
    return state


def save_state(app: App) -> None:
    if app.dry_run:
        return
    app.state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = app.state_path.with_suffix(app.state_path.suffix + ".tmp")
    tmp.write_text(json.dumps(app.state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(app.state_path)


def make_app(dry_run: bool = False) -> App:
    cfg = load_config()
    base_dir = Path(cfg["base_dir"])
    state_path = base_dir / cfg.get("tracking_state_file", "organize_state.json")
    log_path = base_dir / cfg.get("log_file", "organize_log.txt")
    logger = setup_logging(log_path)
    state = load_state(state_path)
    return App(cfg=cfg, base_dir=base_dir, state_path=state_path, log_path=log_path, state=state, logger=logger, dry_run=dry_run)


# ============================================================
# 基础工具
# ============================================================

def now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def sanitize_filename(name: str, fallback: str = "未命名") -> str:
    name = (name or fallback).strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1F]', "_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = fallback
    stem = Path(name).stem
    suffix = Path(name).suffix
    if stem.upper() in WINDOWS_RESERVED_NAMES:
        stem = f"_{stem}"
    if len(stem) > 90:
        stem = stem[:90]
    return f"{stem}{suffix}" if suffix else stem


def sanitize_note(note: str) -> str:
    note = sanitize_filename(note or "待补充", fallback="待补充")
    note = note.replace(" ", "")
    return note[:40] or "待补充"


def unique_path(target_dir: Path, filename: str, create_dir: bool = True) -> Path:
    if create_dir:
        target_dir.mkdir(parents=True, exist_ok=True)
    filename = sanitize_filename(filename)
    path = target_dir / filename
    if not path.exists():
        return path
    stem = path.stem
    suffix = path.suffix
    counter = 2
    while True:
        candidate = target_dir / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def is_meaningful_name(filename: str) -> bool:
    stem = Path(filename).stem.strip()
    if re.fullmatch(r"\d+", stem):
        return False
    if len(stem) <= 4 and not re.search(r"[\u4e00-\u9fff]", stem):
        return False
    generic_patterns = [
        r"^invoice[_\- ]?\d*$", r"^发票[_\- ]?\d*$", r"^pdf[_\- ]?\d*$",
        r"^ofd[_\- ]?\d*$", r"^download[_\- ]?\d*$", r"^attachment[_\- ]?\d*$"
    ]
    lower = stem.lower()
    return not any(re.fullmatch(p, lower, flags=re.IGNORECASE) for p in generic_patterns)


def get_folder_date(folder_name: str) -> Optional[str]:
    m = re.match(r"^(20\d{6})", folder_name)
    return m.group(1) if m else None


def validate_date_yyyymmdd(value: str) -> Optional[str]:
    try:
        dt = datetime.strptime(value, "%Y%m%d")
    except ValueError:
        return None
    if dt.year < 2020 or dt.year > 2035:
        return None
    return dt.strftime("%Y%m%d")


def ensure_sub_folders(app: App, parent: Path) -> None:
    if app.dry_run:
        return
    for sub in app.sub_folders + app.management_folders:
        folder_path(parent, sub).mkdir(parents=True, exist_ok=True)


def find_or_create_folder(app: App, date_str: str, note: str = "待补充") -> Path:
    date_str = validate_date_yyyymmdd(date_str) or datetime.now().strftime("%Y%m%d")
    note = sanitize_note(note)

    if app.base_dir.exists():
        for entry in sorted(app.base_dir.iterdir()):
            if entry.is_dir() and entry.name.startswith(date_str) and entry.name not in app.exclude_folders:
                ensure_sub_folders(app, entry)
                return entry

    folder_name = f"{date_str}_{note}"
    folder = app.base_dir / folder_name
    if app.dry_run:
        app.logger.info(f"[DRY-RUN] 将新建一级文件夹: {folder_name}")
        return folder
    folder.mkdir(parents=True, exist_ok=True)
    ensure_sub_folders(app, folder)
    app.logger.info(f"新建一级文件夹: {folder_name}")
    return folder


# ============================================================
# 文本解析：OFD / PDF
# ============================================================

def parse_ofd(path: Path, app: Optional[App] = None) -> str:
    text_parts: list[str] = []
    try:
        with zipfile.ZipFile(path, "r") as zf:
            for name in zf.namelist():
                if not name.lower().endswith(".xml"):
                    continue
                try:
                    raw = zf.read(name)
                    xml_text = raw.decode("utf-8", errors="replace")
                    xml_text = re.sub(r"<[^>]+>", " ", xml_text)
                    xml_text = re.sub(r"\s+", " ", xml_text)
                    if xml_text.strip():
                        text_parts.append(xml_text)
                except Exception:
                    continue
    except Exception as exc:
        if app:
            app.logger.warning(f"OFD 解析失败: {path.name} — {exc}")
    return "\n".join(text_parts)


def parse_pdf(path: Path, app: Optional[App] = None) -> str:
    # 优先使用 pypdf；如果用户电脑装了 PyPDF2，也可兼容。
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(path))
        parts = []
        for page in reader.pages:
            try:
                parts.append(page.extract_text() or "")
            except Exception:
                continue
        return "\n".join(parts)
    except ImportError:
        try:
            from PyPDF2 import PdfReader  # type: ignore
            reader = PdfReader(str(path))
            parts = []
            for page in reader.pages:
                try:
                    parts.append(page.extract_text() or "")
                except Exception:
                    continue
            return "\n".join(parts)
        except ImportError:
            if app and not app.pdf_notice_printed:
                app.logger.warning("未检测到 pypdf/PyPDF2，PDF 内容解析会降级；run_organize.bat 会尝试自动安装 pypdf。")
                app.pdf_notice_printed = True
            return ""
    except Exception as exc:
        if app:
            app.logger.warning(f"PDF 解析失败: {path.name} — {exc}")
        return ""


def parse_xml(path: Path, app: Optional[App] = None) -> str:
    try:
        raw = path.read_bytes()
    except Exception as exc:
        if app:
            app.logger.warning(f"XML 读取失败: {path.name} — {exc}")
        return ""
    text = raw.decode("utf-8", errors="replace")
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def extract_text(path: Path, app: Optional[App] = None) -> str:
    ext = path.suffix.lower()
    if ext == ".ofd":
        return parse_ofd(path, app)
    if ext == ".pdf":
        return parse_pdf(path, app)
    if ext == ".xml":
        return parse_xml(path, app)
    return ""


# ============================================================
# 日期、城市、分类
# ============================================================

def unique_preserve_order(items: list[str]) -> list[str]:
    seen = set()
    out = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def format_date_parts(y: str, m: str, d: str) -> Optional[str]:
    return validate_date_yyyymmdd(f"{int(y):04d}{int(m):02d}{int(d):02d}")


def dates_from_text(text: str) -> list[str]:
    candidates: list[str] = []
    if not text:
        return []

    patterns = [
        r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日",
        r"(20\d{2})\s*[-/.]\s*(\d{1,2})\s*[-/.]\s*(\d{1,2})",
    ]
    for pattern in patterns:
        for y, m, d in re.findall(pattern, text):
            value = format_date_parts(y, m, d)
            if value:
                candidates.append(value)

    context_pattern = r"(?:开票日期|乘车日期|交易日期|发生日期|入住日期|离店日期|日期|时间)[^0-9]{0,12}(20\d{6})"
    for match in re.findall(context_pattern, text):
        value = validate_date_yyyymmdd(match)
        if value:
            candidates.append(value)
    return unique_preserve_order(candidates)


def dates_after_keywords(text: str, keywords: list[str]) -> list[str]:
    dates: list[str] = []
    date_pattern = r"(20\d{2})\s*(?:年|-|/|\.)\s*(\d{1,2})\s*(?:月|-|/|\.)\s*(\d{1,2})\s*(?:日)?"
    for keyword in keywords:
        pattern = re.escape(keyword) + r"[^0-9A-Za-z]{0,20}" + date_pattern
        for y, m, d in re.findall(pattern, text, flags=re.IGNORECASE):
            value = format_date_parts(y, m, d)
            if value:
                dates.append(value)
    return unique_preserve_order(dates)


def extract_date_evidence(text: str) -> DateEvidence:
    if not text:
        return DateEvidence()

    service_keywords = [
        "乘车日期", "发车日期", "出行日期", "行程日期", "用车时间", "上车时间",
        "入住日期", "离店日期", "入住时间", "离店时间", "航班日期", "起飞日期",
        "服务日期", "发生日期", "交易日期", "消费日期", "日期1"
    ]
    invoice_keywords = ["开票日期", "发票日期"]

    service_dates = dates_after_keywords(text, service_keywords)
    invoice_dates = dates_after_keywords(text, invoice_keywords)

    # 铁路票常见版式是“2026年06月26日 11:00开”，前面不一定有“乘车日期”。
    for y, m, d in re.findall(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日\s*\d{1,2}:\d{2}\s*开", text):
        value = format_date_parts(y, m, d)
        if value:
            service_dates.append(value)

    for y, m, d in re.findall(r"日期\d*\s*[:：]\s*(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", text, flags=re.IGNORECASE):
        value = format_date_parts(y, m, d)
        if value:
            service_dates.append(value)

    service_dates = unique_preserve_order(service_dates)
    invoice_dates = unique_preserve_order(invoice_dates)
    other_dates = [
        d for d in dates_from_text(text)
        if d not in service_dates and d not in invoice_dates
    ]
    return DateEvidence(service_dates=service_dates, invoice_dates=invoice_dates, other_dates=other_dates)


def extract_dates(text: str) -> list[str]:
    evidence = extract_date_evidence(text)
    return unique_preserve_order(evidence.service_dates + evidence.invoice_dates + evidence.other_dates)


def extract_cities(app: App, text: str) -> list[str]:
    if not text:
        return []
    found = [city for city in app.cfg.get("cities", []) if city and city in text]
    return unique_preserve_order(found)


def category_rules(app: App) -> dict[str, dict[str, Any]]:
    raw_categories = app.cfg.get("classification", {}).get("categories", {})
    normalized: dict[str, dict[str, Any]] = {}
    for category, raw_rules in raw_categories.items():
        if not isinstance(raw_rules, dict):
            continue
        label = str(raw_rules.get("label") or category)
        rules = dict(raw_rules)
        rules["label"] = label
        rules["folder"] = str(rules.get("folder") or category)
        normalized[label] = rules
    return normalized


def category_folder(app: App, category: str) -> str:
    rules = category_rules(app).get(category)
    if rules:
        return str(rules.get("folder") or category)
    if category in app.sub_folders:
        return category
    return "其他"


def classify_detailed(app: App, filename: str, text: str) -> ClassificationResult:
    cls_cfg = app.cfg.get("classification", {})
    threshold = int(cls_cfg.get("confidence_threshold", 5))
    filename_weight = int(cls_cfg.get("filename_weight", 6))
    content_weight = int(cls_cfg.get("content_weight", 3))
    strong_weight = int(cls_cfg.get("strong_content_weight", 6))
    categories = category_rules(app)

    name_haystack = filename.lower()
    text_haystack = text.lower()
    scores: dict[str, int] = {}

    for category, rules in categories.items():
        score = 0
        for kw in rules.get("filename_keywords", []):
            if kw and kw.lower() in name_haystack:
                score += filename_weight
        for kw in rules.get("strong_keywords", []):
            if kw and kw.lower() in text_haystack:
                score += strong_weight
        for kw in rules.get("content_keywords", []):
            if kw and kw.lower() in text_haystack:
                score += content_weight

        # 严格识别列车车次：不能再用单独的 “G” 作为关键词。
        if category == "高铁":
            if re.search(r"(?:车次|列车)\s*[:：]?\s*[GDCZTK]\d{1,5}", text, flags=re.IGNORECASE):
                score += strong_weight
            elif re.search(r"[GDCZTK]\d{2,5}", filename, flags=re.IGNORECASE) and any(x in text for x in ["铁路", "乘车", "车票"]):
                score += content_weight
        if category == "机票":
            if re.search(r"(?:航班号\d*|航班)\s*[:：]?\s*[A-Z0-9]{2}\d{3,4}", text, flags=re.IGNORECASE):
                score += strong_weight
            if re.search(r"航段\d*\s*[:：]?\s*[A-Z]{3}\s*[-—]\s*[A-Z]{3}", text, flags=re.IGNORECASE):
                score += content_weight

        scores[category] = score

    if not scores:
        return ClassificationResult("其他", "其他", 0, "低", {})

    best_category, best_score = max(scores.items(), key=lambda item: item[1])
    if best_score < threshold:
        return ClassificationResult("其他", "其他", best_score, "低", scores)

    sorted_scores = sorted(scores.values(), reverse=True)
    second = sorted_scores[1] if len(sorted_scores) > 1 else 0
    margin = best_score - second
    if best_score >= threshold * 2 and margin >= content_weight:
        confidence = "高"
    elif margin >= content_weight or best_score >= threshold:
        confidence = "中"
    else:
        confidence = "低"
    return ClassificationResult(best_category, category_folder(app, best_category), best_score, confidence, scores)


def classify(app: App, filename: str, text: str) -> tuple[str, int, str]:
    result = classify_detailed(app, filename, text)
    return result.category, result.score, result.confidence


def best_business_date(analysis: FileAnalysis, fallback: Optional[str] = None) -> Optional[str]:
    for dates in (analysis.service_dates, analysis.invoice_dates, analysis.other_dates):
        valid = sorted(d for d in unique_preserve_order(dates) if validate_date_yyyymmdd(d))
        if valid:
            return valid[0]
    if fallback and validate_date_yyyymmdd(fallback):
        return fallback
    return None


def extract_detail(category: str, text: str, filename: str = "") -> str:
    haystack = re.sub(r"\s+", " ", text)
    compact = re.sub(r"\s+", "", text)
    if category == "高铁":
        train = re.search(r"\b[GDCZTK]\d{1,5}\b", compact, flags=re.IGNORECASE)
        stations = re.findall(r"([\u4e00-\u9fff]{1,8})\s*站", text)
        if train and len(stations) >= 2:
            return f"{stations[0]}-{stations[1]}_{train.group(0).upper()}"
        if train:
            return train.group(0).upper()
    if category == "机票":
        flight = re.search(r"(?:航班号\d*|航班)\s*[:：]?\s*([A-Z0-9]{2}\d{3,4})", haystack, flags=re.IGNORECASE)
        segment = re.search(r"航段\d*\s*[:：]?\s*([A-Z]{3})\s*[-—]\s*([A-Z]{3})", haystack, flags=re.IGNORECASE)
        parts = []
        if flight:
            parts.append(flight.group(1).upper())
        if segment:
            parts.append(f"{segment.group(1).upper()}-{segment.group(2).upper()}")
        if parts:
            return "_".join(parts)
    platform_keywords = {
        "打车": ["高德", "滴滴", "曹操", "T3", "花小猪", "飞嘀", "风韵", "及时用车", "星徽"],
        "租车": ["一嗨", "神州租车", "携程租车", "别克GL8", "GL8"],
        "快递": ["顺丰", "中通", "圆通", "申通", "韵达", "EMS", "邮政", "京东", "德邦", "极兔", "闪送"],
        "货运": ["货拉拉"],
        "加油充电": ["云快充", "特来电", "星星充电", "加油"],
        "停车": ["停车"],
    }
    for kw in platform_keywords.get(category, []):
        if kw in text or kw in filename:
            return kw
    return ""


def extract_invoice_fields(text: str) -> dict[str, str]:
    compact = re.sub(r"\s+", " ", text or "")
    fields: dict[str, str] = {}

    patterns = {
        "invoice_number": [
            r"发票号码\s*[:：]?\s*([0-9]{8,30})",
            r"发票号\s*[:：]?\s*([0-9]{8,30})",
        ],
        "amount": [
            r"价税合计[（(]小写[）)]?\s*[¥￥]?\s*([0-9]+(?:\.[0-9]{1,2})?)",
            r"小写[）)]?\s*[¥￥]?\s*([0-9]+(?:\.[0-9]{1,2})?)",
            r"合\s*计\s*[¥￥]?\s*[0-9]+(?:\.[0-9]{1,2})?\s*[¥￥]\s*([0-9]+(?:\.[0-9]{1,2})?)",
        ],
        "buyer": [
            r"购买方信息\s*名称\s*[:：]?\s*([^统一纳税销售]{4,80})",
            r"购买方名称\s*[:：]?\s*([^\n\r]{4,80})",
            r"名称\s*[:：]?\s*(北京言鼎[^\s]{0,30})",
        ],
        "seller": [
            r"销售方信息\s*名称\s*[:：]?\s*([^统一纳税购买]{4,80})",
            r"销售方名称\s*[:：]?\s*([^\n\r]{4,80})",
        ],
    }
    for key, candidates in patterns.items():
        for pattern in candidates:
            match = re.search(pattern, compact)
            if match:
                fields[key] = sanitize_note(match.group(1))[:80]
                break

    evidence = extract_date_evidence(compact)
    invoice_date = choose_best_date(evidence.invoice_dates)
    if invoice_date:
        fields["invoice_date"] = invoice_date
    return fields


def build_invoice_key(fields: dict[str, str]) -> str:
    invoice_number = fields.get("invoice_number", "")
    invoice_date = fields.get("invoice_date", "")
    amount = fields.get("amount", "")
    seller = fields.get("seller", "")
    if invoice_number and invoice_date:
        return "|".join([invoice_number, invoice_date, amount, seller])
    return ""


def analyze_content(app: App, filename: str, text: str, context_text: str = "") -> FileAnalysis:
    combined_text = "\n".join(x for x in [text, context_text] if x)
    combined = f"{filename}\n{combined_text}"
    evidence = extract_date_evidence(combined)
    dates = unique_preserve_order(evidence.service_dates + evidence.invoice_dates + evidence.other_dates)
    cities = extract_cities(app, combined)
    overall = classify_detailed(app, filename, combined_text)
    file_only = classify_detailed(app, filename, text)
    context_only = classify_detailed(app, "", context_text)

    reasons: list[str] = []
    threshold = int(app.cfg.get("classification", {}).get("confidence_threshold", 5))
    if (
        file_only.category != "其他"
        and context_only.category != "其他"
        and file_only.category != context_only.category
        and file_only.score >= threshold * 2
        and context_only.score >= threshold * 2
    ):
        reasons.append(f"附件内容与邮件/同包上下文分类冲突: {file_only.category} vs {context_only.category}")

    detail = extract_detail(overall.category, combined_text, filename)
    invoice_fields = extract_invoice_fields(combined_text)
    return FileAnalysis(
        category=overall.category,
        folder=overall.folder,
        score=overall.score,
        confidence=overall.confidence,
        text=text,
        dates=dates,
        service_dates=evidence.service_dates,
        invoice_dates=evidence.invoice_dates,
        other_dates=evidence.other_dates,
        cities=cities,
        detail=detail,
        scores=overall.scores,
        invoice_fields=invoice_fields,
        invoice_key=build_invoice_key(invoice_fields),
        pending_reasons=reasons
    )


def analyze_file(app: App, path: Path, context_text: str = "") -> FileAnalysis:
    text = extract_text(path, app) if path.suffix.lower() in TEXT_INVOICE_EXTS else ""
    if not text and app.cfg.get("ocr", {}).get("enabled", False):
        try:
            from ocr_support import extract_text_with_ocr
            text = extract_text_with_ocr(path, app.base_dir, app.cfg.get("ocr", {}), logger=app.logger)
        except Exception as exc:
            app.logger.warning(f"OCR 兜底失败: {path.name} — {exc}")
    analysis = analyze_content(app, path.name, text, context_text=context_text)

    if path.suffix.lower() in TEXT_INVOICE_EXTS and not text and app.cfg.get("move_unreadable_to_pending", True):
        if not is_meaningful_name(path.name) and analysis.category == "其他":
            analysis.pending_reasons.append("文件名无信息且内容不可解析")
        elif analysis.category == "其他":
            analysis.pending_reasons.append("内容不可解析且无法可靠分类")
    return analysis


def choose_best_date(dates: list[str], fallback: Optional[str] = None) -> Optional[str]:
    valid = sorted(d for d in unique_preserve_order(dates) if validate_date_yyyymmdd(d))
    if valid:
        return valid[0]
    if fallback and validate_date_yyyymmdd(fallback):
        return fallback
    return None


def choose_best_evidence_date(evidence: DateEvidence, fallback: Optional[str] = None) -> Optional[str]:
    for dates in (evidence.service_dates, evidence.invoice_dates, evidence.other_dates):
        best = choose_best_date(dates)
        if best:
            return best
    if fallback and validate_date_yyyymmdd(fallback):
        return fallback
    return None


# ============================================================
# ZIP 安全解压
# ============================================================

def decode_zip_member_name(info: zipfile.ZipInfo) -> str:
    name = info.filename
    # 如果 ZIP 没有 UTF-8 标记，中文文件名常被按 cp437 解码，需要尝试还原 GBK。
    if not (info.flag_bits & 0x800):
        try:
            name = name.encode("cp437").decode("gbk")
        except Exception:
            pass
    return name.replace("\\", "/")


def is_safe_zip_member(name: str) -> bool:
    pure = PurePosixPath(name)
    if pure.is_absolute():
        return False
    if any(part in ("..", "") for part in pure.parts):
        return False
    return True


def safe_extract_zip(app: App, zip_path: Path, dest_dir: Path) -> list[Path]:
    zcfg = app.cfg.get("zip", {})
    max_files = int(zcfg.get("max_files", 200))
    max_single = int(zcfg.get("max_single_file_mb", 50)) * 1024 * 1024
    max_total = int(zcfg.get("max_total_mb", 300)) * 1024 * 1024

    extracted: list[Path] = []
    total_size = 0
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            members = [m for m in zf.infolist() if not m.is_dir()]
            if len(members) > max_files:
                app.logger.warning(f"ZIP 文件数量过多，已跳过: {zip_path.name}，数量={len(members)}")
                return extracted

            for info in members:
                raw_name = decode_zip_member_name(info)
                if not is_safe_zip_member(raw_name):
                    app.logger.warning(f"ZIP 内存在不安全路径，已跳过: {zip_path.name} -> {raw_name}")
                    continue

                suffix = Path(raw_name).suffix.lower()
                if suffix not in INVOICE_EXTS:
                    continue

                if info.file_size > max_single:
                    app.logger.warning(f"ZIP 内文件过大，已跳过: {zip_path.name} -> {raw_name}")
                    continue

                total_size += info.file_size
                if total_size > max_total:
                    app.logger.warning(f"ZIP 解压总量超过限制，停止继续解压: {zip_path.name}")
                    break

                safe_name = sanitize_filename(Path(raw_name).name or f"extracted{suffix}")
                target = unique_path(dest_dir, safe_name)
                with zf.open(info, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
                extracted.append(target)
    except zipfile.BadZipFile:
        app.logger.warning(f"ZIP 文件损坏或格式异常: {zip_path.name}")
    except Exception as exc:
        app.logger.warning(f"ZIP 解压失败: {zip_path.name} — {exc}")
    return extracted


# ============================================================
# 文件移动、去重、归档
# ============================================================

def record_hash(app: App, sha: str, target: Path, source: str) -> None:
    app.state.setdefault("hashes", {})[sha] = {
        "path": str(target),
        "source": source,
        "recorded_at": now_str()
    }
    # 控制状态文件体积：保留最近约 5000 条哈希记录。
    hashes = app.state.get("hashes", {})
    if len(hashes) > 5000:
        items = list(hashes.items())[-5000:]
        app.state["hashes"] = dict(items)


def duplicate_info_for(app: App, sha: str, source_path: Path) -> Optional[dict[str, Any]]:
    if not sha:
        return None
    info = app.state.get("hashes", {}).get(sha)
    if not info:
        return None
    recorded = Path(str(info.get("path", "")))
    try:
        if recorded.exists() and source_path.exists() and recorded.resolve() == source_path.resolve():
            return None
    except Exception:
        pass
    if not recorded.exists():
        return None
    return info


def make_preferred_filename(
    dest_dir: Path,
    original: Path,
    category: str,
    duplicate_prefix: str = "",
    analysis: Optional[FileAnalysis] = None
) -> str:
    if is_meaningful_name(original.name):
        base_name = sanitize_filename(original.name)
        if duplicate_prefix:
            base_name = sanitize_filename(f"{duplicate_prefix}_{base_name}")
        return base_name

    suffix = original.suffix.lower() or ".pdf"
    if analysis:
        date = best_business_date(analysis) or datetime.now().strftime("%Y%m%d")
        parts = [date, analysis.category]
        if analysis.detail:
            parts.append(analysis.detail)
        prefix = duplicate_prefix or "_".join(parts)
    else:
        prefix = duplicate_prefix or category
    seq = 1
    while True:
        name = sanitize_filename(f"{prefix}_{seq:03d}{suffix}")
        if not (dest_dir / name).exists():
            return name
        seq += 1


def move_to_dir(app: App, source: Path, dest_dir: Path, preferred_name: str) -> Path:
    preferred_name = sanitize_filename(preferred_name)
    try:
        if source.parent.resolve() == dest_dir.resolve() and source.name == preferred_name:
            app.logger.info(f"无需移动: {source.name} 已在目标目录")
            return source
    except Exception:
        pass
    target = unique_path(dest_dir, preferred_name, create_dir=not app.dry_run)
    if app.dry_run:
        app.logger.info(f"[DRY-RUN] 将移动: {source} -> {target}")
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))
    return target


def move_invoice_file(app: App, filepath: Path, parent: Path, source: str = "local", context_text: str = "") -> Optional[Path]:
    if not filepath.exists() or not filepath.is_file():
        return None

    ext = filepath.suffix.lower()
    if ext not in TEXT_INVOICE_EXTS:
        app.logger.info(f"跳过非 PDF/OFD 文件: {filepath.name}")
        return None

    ensure_sub_folders(app, parent)
    analysis = analyze_file(app, filepath, context_text=context_text)

    try:
        sha = file_sha256(filepath)
    except Exception as exc:
        analysis.pending_reasons.append(f"无法计算哈希: {exc}")
        sha = ""

    duplicate_info = duplicate_info_for(app, sha, filepath)
    if duplicate_info:
        analysis.pending_reasons.append(f"疑似重复，首次归档位置: {duplicate_info.get('path', '')}")

    if analysis.pending_reasons:
        dest_folder_name = "待确认"
        duplicate_prefix = "重复" if duplicate_info else "待确认"
    else:
        dest_folder_name = analysis.folder
        duplicate_prefix = ""

    dest_dir = folder_path(parent, dest_folder_name)
    preferred = make_preferred_filename(dest_dir, filepath, dest_folder_name, duplicate_prefix=duplicate_prefix, analysis=analysis)
    target = move_to_dir(app, filepath, dest_dir, preferred)

    if sha and not duplicate_info:
        record_hash(app, sha, target, source)
        save_state(app)

    reason_text = f"；原因：{'、'.join(analysis.pending_reasons)}" if analysis.pending_reasons else ""
    app.logger.info(
        f"归档: {filepath.name} -> {dest_folder_name}/{target.name} "
        f"[类别={analysis.category}, 置信度={analysis.confidence}, 分数={analysis.score}{reason_text}]"
    )
    return target


def move_original_zip(app: App, zip_path: Path, parent: Path, source: str = "local") -> Optional[Path]:
    if not zip_path.exists():
        return None
    ensure_sub_folders(app, parent)

    try:
        sha = file_sha256(zip_path)
    except Exception:
        sha = ""

    duplicate_info = duplicate_info_for(app, sha, zip_path)
    if duplicate_info:
        dest_dir = folder_path(parent, "待确认")
        preferred = make_preferred_filename(dest_dir, zip_path, "重复", duplicate_prefix="重复压缩包")
        target = move_to_dir(app, zip_path, dest_dir, preferred)
        app.logger.info(f"归档: {zip_path.name} -> 待确认/{target.name} [疑似重复压缩包]")
        return target

    dest_dir = folder_path(parent, "原始压缩包")
    preferred = make_preferred_filename(dest_dir, zip_path, "原始压缩包")
    target = move_to_dir(app, zip_path, dest_dir, preferred)
    if sha:
        record_hash(app, sha, target, source)
        save_state(app)
    app.logger.info(f"保留原始压缩包: {zip_path.name} -> 原始压缩包/{target.name}")
    return target


def grouped_invoice_files(files: list[Path]) -> list[list[Path]]:
    groups: dict[str, list[Path]] = {}
    for path in files:
        key = path.stem.lower()
        groups.setdefault(key, []).append(path)
    return list(groups.values())


def build_group_context(app: App, files: list[Path], context_text: str = "") -> str:
    parts = [context_text] if context_text else []
    parts.extend(path.name for path in files)
    for path in files:
        if path.suffix.lower() in TEXT_INVOICE_EXTS:
            text = extract_text(path, app)
            if text:
                parts.append(text)
    return "\n".join(parts)


def process_text_invoice_group(app: App, files: list[Path], parent: Path, source: str, context_text: str = "") -> None:
    group_context = build_group_context(app, files, context_text=context_text)
    for file_path in sorted(files):
        if file_path.exists():
            move_invoice_file(app, file_path, parent, source=source, context_text=group_context)


def process_single_file(app: App, filepath: Path, parent: Path, source: str = "local", depth: int = 0, context_text: str = "") -> None:
    if not filepath.exists() or not filepath.is_file():
        return

    ext = filepath.suffix.lower()
    if ext not in INVOICE_EXTS:
        return

    max_depth = int(app.cfg.get("zip", {}).get("max_depth", 2))
    if ext == ".zip":
        if depth > max_depth:
            app.logger.warning(f"ZIP 嵌套层级超过限制，已跳过: {filepath.name}")
            move_original_zip(app, filepath, parent, source=source)
            return

        with tempfile.TemporaryDirectory(prefix="invoice_zip_") as tmp:
            tmp_path = Path(tmp)
            extracted_files = safe_extract_zip(app, filepath, tmp_path)
            nested_zips = [p for p in extracted_files if p.suffix.lower() == ".zip"]
            text_files = [p for p in extracted_files if p.suffix.lower() in TEXT_INVOICE_EXTS]
            for group in grouped_invoice_files(text_files):
                process_text_invoice_group(app, group, parent, source=f"{source}:zip", context_text=context_text)
            for extracted in nested_zips:
                if extracted.exists():
                    process_single_file(app, extracted, parent, source=f"{source}:zip", depth=depth + 1, context_text=context_text)

        move_original_zip(app, filepath, parent, source=source)
        return

    move_invoice_file(app, filepath, parent, source=source, context_text=context_text)


# ============================================================
# 结构化预览、执行、回滚
# ============================================================

def plan_item_to_dict(item: PlanItem) -> dict[str, Any]:
    return {
        "id": item.id,
        "action": item.action,
        "source_path": item.source_path,
        "project_dir": item.project_dir,
        "target_folder": item.target_folder,
        "target_name": item.target_name,
        "target_path": item.target_path,
        "category": item.category,
        "confidence": item.confidence,
        "score": item.score,
        "business_date": item.business_date,
        "invoice_date": item.invoice_date,
        "cities": item.cities,
        "amount": item.amount,
        "invoice_number": item.invoice_number,
        "invoice_key": item.invoice_key,
        "duplicate": item.duplicate,
        "reasons": item.reasons,
        "selected": item.selected,
    }


def plan_item_from_dict(data: dict[str, Any]) -> PlanItem:
    return PlanItem(
        id=str(data.get("id", "")),
        action=str(data.get("action", "move_file")),
        source_path=str(data.get("source_path", "")),
        project_dir=str(data.get("project_dir", "")),
        target_folder=str(data.get("target_folder", "其他")),
        target_name=str(data.get("target_name", "")),
        target_path=str(data.get("target_path", "")),
        category=str(data.get("category", "其他")),
        confidence=str(data.get("confidence", "低")),
        score=int(data.get("score", 0) or 0),
        business_date=str(data.get("business_date", "")),
        invoice_date=str(data.get("invoice_date", "")),
        cities=list(data.get("cities", []) or []),
        amount=str(data.get("amount", "")),
        invoice_number=str(data.get("invoice_number", "")),
        invoice_key=str(data.get("invoice_key", "")),
        duplicate=bool(data.get("duplicate", False)),
        reasons=list(data.get("reasons", []) or []),
        selected=bool(data.get("selected", True)),
    )


def analyze_plan_file(app: App, filepath: Path, parent: Path, index: int) -> Optional[PlanItem]:
    if not filepath.exists() or not filepath.is_file():
        return None
    if filepath.suffix.lower() == ".zip":
        target_folder = "原始压缩包"
        dest_dir = folder_path(parent, target_folder)
        target_name = make_preferred_filename(dest_dir, filepath, target_folder)
        target_path = str(dest_dir / target_name)
        return PlanItem(
            id=f"local-{index:04d}",
            action="process_zip",
            source_path=str(filepath),
            project_dir=str(parent),
            target_folder=target_folder,
            target_name=target_name,
            target_path=target_path,
            category="压缩包",
            confidence="中",
            score=0,
            reasons=["ZIP 会在执行时解压，原始压缩包会保留到原始压缩包目录。"],
            selected=False,
        )

    if filepath.suffix.lower() not in TEXT_INVOICE_EXTS:
        return None

    analysis = analyze_file(app, filepath)
    sha = ""
    try:
        sha = file_sha256(filepath)
    except Exception as exc:
        analysis.pending_reasons.append(f"无法计算哈希: {exc}")
    duplicate_info = duplicate_info_for(app, sha, filepath)
    if duplicate_info:
        analysis.pending_reasons.append(f"疑似重复，首次归档位置: {duplicate_info.get('path', '')}")

    if analysis.pending_reasons:
        target_folder = "待确认"
        duplicate_prefix = "重复" if duplicate_info else "待确认"
    else:
        target_folder = analysis.folder
        duplicate_prefix = ""
    dest_dir = folder_path(parent, target_folder)
    target_name = make_preferred_filename(dest_dir, filepath, target_folder, duplicate_prefix=duplicate_prefix, analysis=analysis)
    target_path = str(dest_dir / target_name)
    return PlanItem(
        id=f"local-{index:04d}",
        action="move_file",
        source_path=str(filepath),
        project_dir=str(parent),
        target_folder=target_folder,
        target_name=target_name,
        target_path=target_path,
        category=analysis.category,
        confidence=analysis.confidence,
        score=analysis.score,
        business_date=best_business_date(analysis) or "",
        invoice_date=analysis.invoice_fields.get("invoice_date", ""),
        cities=analysis.cities,
        amount=analysis.invoice_fields.get("amount", ""),
        invoice_number=analysis.invoice_fields.get("invoice_number", ""),
        invoice_key=analysis.invoice_key,
        duplicate=bool(duplicate_info),
        reasons=analysis.pending_reasons,
    )


def build_plan(app: App) -> dict[str, Any]:
    items: list[PlanItem] = []
    if not app.base_dir.exists():
        return {"version": 1, "created_at": now_str(), "base_dir": str(app.base_dir), "items": []}

    counter = 1
    for folder in sorted(app.base_dir.iterdir()):
        if not folder.is_dir() or folder.name in app.exclude_folders:
            continue
        if not get_folder_date(folder.name):
            continue
        for file_path in collect_loose_files(app, folder):
            item = analyze_plan_file(app, file_path, folder, counter)
            if item:
                items.append(item)
                counter += 1
    return {
        "version": 1,
        "created_at": now_str(),
        "base_dir": str(app.base_dir),
        "items": [plan_item_to_dict(item) for item in items],
    }


def write_json_file(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def load_json_file(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def execute_plan(app: App, plan: dict[str, Any]) -> dict[str, Any]:
    run_id = datetime.now().strftime("run_%Y%m%d_%H%M%S")
    run: dict[str, Any] = {
        "version": 1,
        "run_id": run_id,
        "created_at": now_str(),
        "base_dir": str(app.base_dir),
        "actions": [],
    }

    for raw_item in plan.get("items", []):
        item = plan_item_from_dict(raw_item)
        if not item.selected:
            continue
        source = Path(item.source_path)
        action: dict[str, Any] = {
            "id": item.id,
            "action": item.action,
            "source_path": str(source),
            "target_path": item.target_path,
            "status": "pending",
            "error": "",
        }
        try:
            if not source.exists():
                raise FileNotFoundError(str(source))

            if item.action == "process_zip":
                before = source.exists()
                process_single_file(app, source, Path(item.project_dir), source="plan")
                action["status"] = "done" if before and not source.exists() else "done"
                action["note"] = "ZIP 已由整理引擎处理，具体解压文件以日志和哈希状态为准。"
            else:
                target = Path(item.target_path)
                if not target.name:
                    target = folder_path(Path(item.project_dir), item.target_folder) / sanitize_filename(item.target_name or source.name)
                target.parent.mkdir(parents=True, exist_ok=True)
                final_target = unique_path(target.parent, target.name)
                sha = file_sha256(source)
                shutil.move(str(source), str(final_target))
                record_hash(app, sha, final_target, "plan")
                action["target_path"] = str(final_target)
                action["status"] = "done"
            save_state(app)
        except Exception as exc:
            action["status"] = "error"
            action["error"] = f"{type(exc).__name__}: {exc}"
        run["actions"].append(action)

    run_dir = app.base_dir / "organize_runs"
    write_json_file(run_dir / f"{run_id}.json", run)
    return run


def rollback_run(run: dict[str, Any]) -> dict[str, Any]:
    report = {
        "version": 1,
        "rolled_back_at": now_str(),
        "run_id": run.get("run_id", ""),
        "actions": [],
    }
    for action in reversed(run.get("actions", [])):
        source = Path(str(action.get("source_path", "")))
        target = Path(str(action.get("target_path", "")))
        result = {
            "id": action.get("id", ""),
            "source_path": str(source),
            "target_path": str(target),
            "status": "pending",
            "error": "",
        }
        try:
            if action.get("status") != "done":
                result["status"] = "skipped"
                result["error"] = "原动作未成功。"
            elif not target.exists():
                result["status"] = "skipped"
                result["error"] = "目标文件不存在，可能已被手动移动。"
            elif source.exists():
                result["status"] = "skipped"
                result["error"] = "源路径已存在，避免覆盖。"
            else:
                source.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(target), str(source))
                result["status"] = "done"
        except Exception as exc:
            result["status"] = "error"
            result["error"] = f"{type(exc).__name__}: {exc}"
        report["actions"].append(result)
    return report


# ============================================================
# 邮箱模块
# ============================================================

def get_auth_code(app: App) -> str:
    env_name = app.cfg.get("auth_code_env", "QQ_MAIL_AUTH_CODE")
    code = os.environ.get(env_name, "").strip()
    if code:
        return code

    legacy = str(app.cfg.get("auth_code", "")).strip()
    if legacy:
        app.logger.warning("检测到 config.json 中仍存在 auth_code。建议删除该字段，改用 Windows 环境变量。")
        return legacy

    if sys.stdin.isatty():
        print(f"未检测到环境变量 {env_name}。请输入 QQ 邮箱 IMAP 授权码。")
        code = getpass.getpass("授权码（输入时不显示）：").strip()
        if code:
            os.environ[env_name] = code
            if os.name == "nt":
                try:
                    subprocess.run(["setx", env_name, code], check=False, capture_output=True, text=True)
                    print(f"已保存到 Windows 用户环境变量：{env_name}。")
                except Exception:
                    print("授权码已在本次运行中使用，但未能写入 Windows 环境变量。")
            return code

    raise RuntimeError(f"缺少 QQ 邮箱授权码。请先运行 setup_auth_code.bat，或设置环境变量 {env_name}。")


def connect_imap(app: App) -> imaplib.IMAP4_SSL:
    email_addr = app.cfg.get("email", "")
    if not email_addr:
        raise RuntimeError("config.json 中 email 为空。")
    auth_code = get_auth_code(app)
    mail = imaplib.IMAP4_SSL(app.cfg["imap_server"], int(app.cfg["imap_port"]), timeout=20)
    mail.login(email_addr, auth_code)
    return mail


def select_mailbox(app: App, mail: imaplib.IMAP4_SSL) -> bool:
    mailbox = app.cfg.get("search_mailbox", "INBOX")
    status, _ = mail.select(mailbox)
    if status != "OK":
        app.logger.error(f"无法选择邮箱: {mailbox}")
        return False
    return True


def get_current_max_uid(mail: imaplib.IMAP4_SSL) -> int:
    status, data = mail.uid("search", None, "ALL")
    if status == "OK" and data and data[0]:
        return max(int(uid) for uid in data[0].split())
    return 0


def initialize_mail_tracking_if_needed(app: App, mail: imaplib.IMAP4_SSL) -> bool:
    mail_state = app.state.setdefault("mail", {})
    if mail_state.get("last_uid") is not None:
        return False

    if not select_mailbox(app, mail):
        return False

    if app.cfg.get("skip_history_on_first_run", True):
        max_uid = get_current_max_uid(mail)
        mail_state["last_uid"] = max_uid
        mail_state["initialized_at"] = now_str()
        mail_state["mode"] = "skip_history_on_first_run"
        save_state(app)
        app.logger.info(f"首次启用：已记录当前最大 UID={max_uid}，历史邮件不再自动处理。")
        return True

    mail_state["last_uid"] = 0
    mail_state["initialized_at"] = now_str()
    mail_state["mode"] = "process_from_beginning"
    save_state(app)
    return False


def decode_email_header_value(value: Any) -> str:
    if value is None:
        return ""
    parts = decode_header(str(value))
    out = []
    for text, charset in parts:
        if isinstance(text, bytes):
            try:
                out.append(text.decode(charset or "utf-8", errors="replace"))
            except (LookupError, TypeError):
                out.append(text.decode("utf-8", errors="replace"))
        else:
            out.append(str(text))
    return "".join(out)


def infer_ext_from_part(part: email.message.Message, filename: str) -> str:
    suffix = Path(filename).suffix.lower()
    if suffix:
        return suffix
    ctype = part.get_content_type().lower()
    if ctype == "application/pdf":
        return ".pdf"
    if ctype in {"application/zip", "application/x-zip-compressed"}:
        return ".zip"
    if "ofd" in ctype:
        return ".ofd"
    if "xml" in ctype:
        return ".xml"
    return ""


def html_to_text(value: str) -> str:
    value = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
    value = re.sub(r"(?i)<br\s*/?>", "\n", value)
    value = re.sub(r"(?i)</p\s*>", "\n", value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    return re.sub(r"\s+", " ", value).strip()


def extract_email_body_text(msg: email.message.EmailMessage) -> str:
    plain_parts: list[str] = []
    html_parts: list[str] = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        if part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type().lower()
        if ctype not in {"text/plain", "text/html"}:
            continue
        try:
            content = part.get_content()
        except Exception:
            payload = part.get_payload(decode=True)
            if not payload:
                continue
            charset = part.get_content_charset() or "utf-8"
            content = payload.decode(charset, errors="replace")
        if ctype == "text/plain":
            plain_parts.append(str(content))
        else:
            html_parts.append(html_to_text(str(content)))
    text = "\n".join(plain_parts or html_parts)
    return re.sub(r"\s+", " ", text).strip()


def email_context_text(msg: email.message.EmailMessage, subject: str) -> str:
    sender = decode_email_header_value(msg.get("From"))
    body = extract_email_body_text(msg)
    return "\n".join(x for x in [subject, sender, body] if x)


def extract_invoice_attachments(msg: email.message.EmailMessage, uid: int) -> list[tuple[str, bytes]]:
    attachments: list[tuple[str, bytes]] = []
    for part in msg.walk():
        if part.is_multipart():
            continue
        filename = decode_email_header_value(part.get_filename())
        content_disposition = part.get_content_disposition()
        if content_disposition != "attachment" and not filename:
            continue

        ext = infer_ext_from_part(part, filename)
        if ext not in INVOICE_EXTS:
            continue

        payload = part.get_payload(decode=True)
        if not payload:
            continue

        safe_name = sanitize_filename(filename or f"invoice_uid_{uid}{ext}")
        if not Path(safe_name).suffix:
            safe_name = f"{safe_name}{ext}"
        attachments.append((safe_name, payload))
    return attachments


def parse_email_date(date_header: str) -> str:
    try:
        dt = email.utils.parsedate_to_datetime(date_header)
        if dt is not None:
            return dt.strftime("%Y%m%d")
    except Exception:
        pass
    return datetime.now().strftime("%Y%m%d")


def analyze_attachment_payloads(app: App, attachments: list[tuple[str, bytes]], context_text: str, fallback_date: Optional[str] = None) -> tuple[str, str]:
    evidence = extract_date_evidence(context_text)
    all_service_dates: list[str] = list(evidence.service_dates)
    all_invoice_dates: list[str] = list(evidence.invoice_dates)
    all_other_dates: list[str] = list(evidence.other_dates)
    all_cities: list[str] = extract_cities(app, context_text)

    with tempfile.TemporaryDirectory(prefix="invoice_email_probe_") as tmp:
        tmp_path = Path(tmp)
        for att_name, payload in attachments:
            suffix = Path(att_name).suffix.lower() or ".pdf"
            probe = unique_path(tmp_path, sanitize_filename(att_name or f"probe{suffix}"))
            probe.write_bytes(payload)

            if suffix == ".zip":
                zip_tmp = tmp_path / f"unzipped_{probe.stem}"
                zip_tmp.mkdir(exist_ok=True)
                for extracted in safe_extract_zip(app, probe, zip_tmp):
                    if extracted.suffix.lower() in TEXT_INVOICE_EXTS:
                        analysis = analyze_file(app, extracted, context_text=context_text)
                        all_service_dates.extend(analysis.service_dates)
                        all_invoice_dates.extend(analysis.invoice_dates)
                        all_other_dates.extend(analysis.other_dates)
                        all_cities.extend(analysis.cities)
            elif suffix in TEXT_INVOICE_EXTS:
                analysis = analyze_file(app, probe, context_text=context_text)
                all_service_dates.extend(analysis.service_dates)
                all_invoice_dates.extend(analysis.invoice_dates)
                all_other_dates.extend(analysis.other_dates)
                all_cities.extend(analysis.cities)

    best_date = choose_best_evidence_date(
        DateEvidence(
            service_dates=unique_preserve_order(all_service_dates),
            invoice_dates=unique_preserve_order(all_invoice_dates),
            other_dates=unique_preserve_order(all_other_dates)
        ),
        fallback=fallback_date
    )
    cities = unique_preserve_order([c for c in all_cities if c])
    note = "、".join(cities[:3]) if cities else "待补充"
    return best_date, note


def search_new_uids(app: App, mail: imaplib.IMAP4_SSL) -> list[int]:
    if not select_mailbox(app, mail):
        return []
    last_uid = int(app.state.setdefault("mail", {}).get("last_uid", 0) or 0)
    status, data = mail.uid("search", None, "UID", f"{last_uid + 1}:*")
    if status != "OK" or not data or not data[0]:
        return []
    uids = sorted(int(uid) for uid in data[0].split() if int(uid) > last_uid)
    max_scan = int(app.cfg.get("max_scan_new_messages", 200))
    if len(uids) > max_scan:
        app.logger.info(f"发现 {len(uids)} 封新邮件，本次扫描前 {max_scan} 封。")
        uids = uids[:max_scan]
    return uids


def fetch_message(app: App, mail: imaplib.IMAP4_SSL, uid: int) -> Optional[email.message.EmailMessage]:
    status, msg_data = mail.uid("fetch", str(uid), "(BODY.PEEK[])")
    if status != "OK" or not msg_data:
        app.logger.warning(f"邮件读取失败，UID={uid}")
        return None
    raw_email = None
    for part in msg_data:
        if isinstance(part, tuple):
            raw_email = part[1]
            break
    if raw_email is None:
        return None
    return email.message_from_bytes(raw_email, policy=policy.default)


def update_last_uid(app: App, uid: int) -> None:
    app.state.setdefault("mail", {})["last_uid"] = uid
    save_state(app)


def process_email_attachments(app: App, mail: imaplib.IMAP4_SSL, uid: int, msg: email.message.EmailMessage) -> bool:
    subject = decode_email_header_value(msg.get("Subject"))
    date_header = str(msg.get("Date", ""))
    attachments = extract_invoice_attachments(msg, uid)
    if not attachments:
        return False

    fallback_date = parse_email_date(date_header)
    context_text = email_context_text(msg, subject)
    best_date, note = analyze_attachment_payloads(app, attachments, context_text, fallback_date=fallback_date)
    if not best_date:
        best_date = fallback_date
    folder = find_or_create_folder(app, best_date, note)

    app.logger.info(f"处理邮件 UID={uid}: {subject[:80]}，附件数={len(attachments)}，目标={folder.name}")

    for att_name, payload in attachments:
        if app.dry_run:
            with tempfile.TemporaryDirectory(prefix="invoice_email_dry_run_") as tmp:
                target = unique_path(Path(tmp), sanitize_filename(att_name))
                target.write_bytes(payload)
                process_single_file(app, target, folder, source=f"email_uid_{uid}", context_text=context_text)
        else:
            target = unique_path(folder, sanitize_filename(att_name))
            target.write_bytes(payload)
            process_single_file(app, target, folder, source=f"email_uid_{uid}", context_text=context_text)

    message_id = str(msg.get("Message-ID", ""))
    app.state.setdefault("messages", {})[str(uid)] = {
        "message_id": message_id,
        "subject": subject,
        "processed_at": now_str(),
        "attachment_count": len(attachments),
        "folder": str(folder)
    }
    save_state(app)

    if app.cfg.get("mark_processed_emails_as_read", True) and not app.dry_run:
        try:
            mail.uid("store", str(uid), "+FLAGS", "\\Seen")
        except Exception:
            pass
    return True


def download_email_attachments(app: App) -> None:
    app.logger.info("=" * 60)
    app.logger.info("检查邮箱新发票")

    try:
        mail = connect_imap(app)
    except (socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
        app.logger.warning(f"邮箱连接失败，跳过邮箱步骤: {exc}")
        return
    except imaplib.IMAP4.error as exc:
        app.logger.warning(f"邮箱登录失败，跳过邮箱步骤。请检查邮箱地址、IMAP 开关和授权码: {exc}")
        return
    except Exception as exc:
        app.logger.warning(f"邮箱模块初始化失败，跳过邮箱步骤: {type(exc).__name__}: {exc}")
        return

    try:
        initialized_and_skipped = initialize_mail_tracking_if_needed(app, mail)
        if initialized_and_skipped:
            return

        uids = search_new_uids(app, mail)
        if not uids:
            app.logger.info("没有新邮件需要扫描。")
            return

        invoice_email_count = 0
        max_invoice_emails = int(app.cfg.get("max_invoice_emails_per_run", 50))

        for uid in uids:
            try:
                msg = fetch_message(app, mail, uid)
                if msg is None:
                    continue

                processed = process_email_attachments(app, mail, uid, msg)
                if processed:
                    invoice_email_count += 1
                update_last_uid(app, uid)

                if invoice_email_count >= max_invoice_emails:
                    app.logger.info(f"达到单次处理上限：{max_invoice_emails} 封发票邮件。")
                    break
            except Exception as exc:
                app.logger.error(f"处理邮件失败，UID={uid}: {type(exc).__name__}: {exc}")
                # 不更新该 UID，下次运行会重试。
                break

        if invoice_email_count == 0:
            app.logger.info("扫描到新邮件，但没有发现新的发票附件。")
        else:
            app.logger.info(f"邮箱步骤完成：处理发票邮件 {invoice_email_count} 封。")
    finally:
        try:
            mail.logout()
        except Exception:
            pass


# ============================================================
# 本地扫描
# ============================================================

def is_invoice_file(path: Path) -> bool:
    return path.is_file() and path.suffix.lower() in INVOICE_EXTS


def collect_loose_files(app: App, folder: Path) -> list[Path]:
    loose: list[Path] = []
    for item in folder.iterdir():
        if item.name in CONTROL_FILES:
            continue
        if item.is_file():
            if is_invoice_file(item):
                loose.append(item)
            continue
    pending_dir = folder_path(folder, "待确认")
    if pending_dir.exists():
        for item in pending_dir.iterdir():
            if item.is_file() and item.suffix.lower() in TEXT_INVOICE_EXTS:
                loose.append(item)
    return loose


def scan_local_folders(app: App) -> None:
    app.logger.info("=" * 60)
    app.logger.info("扫描本地一级文件夹")

    if not app.base_dir.exists():
        app.logger.warning(f"基础目录不存在: {app.base_dir}")
        return

    processed_count = 0
    for folder in sorted(app.base_dir.iterdir()):
        if not folder.is_dir():
            continue
        if folder.name in app.exclude_folders:
            continue

        date_str = get_folder_date(folder.name)
        if not date_str:
            continue

        ensure_sub_folders(app, folder)
        loose_files = collect_loose_files(app, folder)
        if not loose_files:
            continue

        app.logger.info(f"处理本地文件夹: {folder.name}，发现散落发票文件 {len(loose_files)} 个")
        for file_path in loose_files:
            if file_path.exists():
                try:
                    process_single_file(app, file_path, folder, source="local")
                    processed_count += 1
                except Exception as exc:
                    app.logger.error(f"处理本地文件失败: {file_path} — {type(exc).__name__}: {exc}")

    if processed_count == 0:
        app.logger.info("没有需要处理的本地散落发票。")
    else:
        app.logger.info(f"本地扫描完成：处理散落发票文件 {processed_count} 个。")


# ============================================================
# 主流程
# ============================================================

def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="报销发票自动整理工具")
    parser.add_argument("--dry-run", action="store_true", help="只预览将要移动的文件，不写入文件或状态")
    parser.add_argument("--preview-json", help="生成结构化预览 JSON，不移动文件")
    parser.add_argument("--execute", help="执行指定预览 JSON 中勾选的移动动作")
    parser.add_argument("--rollback", help="按指定运行清单 JSON 回滚")
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> int:
    args = parse_args(argv)
    app = make_app(dry_run=args.dry_run)
    if not app.dry_run:
        app.base_dir.mkdir(parents=True, exist_ok=True)

    if args.preview_json:
        plan = build_plan(app)
        write_json_file(Path(args.preview_json), plan)
        app.logger.info(f"已生成结构化预览: {args.preview_json}，项目数={len(plan.get('items', []))}")
        return 0

    if args.execute:
        plan = load_json_file(Path(args.execute))
        run = execute_plan(app, plan)
        done = sum(1 for action in run.get("actions", []) if action.get("status") == "done")
        errors = sum(1 for action in run.get("actions", []) if action.get("status") == "error")
        app.logger.info(f"执行完成: {run.get('run_id')}，成功={done}，错误={errors}")
        return 0 if errors == 0 else 1

    if args.rollback:
        run = load_json_file(Path(args.rollback))
        report = rollback_run(run)
        done = sum(1 for action in report.get("actions", []) if action.get("status") == "done")
        skipped = sum(1 for action in report.get("actions", []) if action.get("status") == "skipped")
        errors = sum(1 for action in report.get("actions", []) if action.get("status") == "error")
        report_path = Path(args.rollback).with_suffix(".rollback.json")
        write_json_file(report_path, report)
        app.logger.info(f"回滚完成: 成功={done}，跳过={skipped}，错误={errors}，报告={report_path}")
        return 0 if errors == 0 else 1

    app.logger.info("=" * 60)
    app.logger.info("报销文件整理开始 v5.2")
    app.logger.info(f"基础目录: {app.base_dir}")
    if app.dry_run:
        app.logger.info("DRY-RUN 模式：只预览，不移动文件、不保存状态、不标记邮件已读。")

    try:
        download_email_attachments(app)
    except Exception as exc:
        app.logger.error(f"邮箱步骤异常: {type(exc).__name__}: {exc}")

    try:
        scan_local_folders(app)
    except Exception as exc:
        app.logger.error(f"本地扫描步骤异常: {type(exc).__name__}: {exc}")

    save_state(app)
    app.logger.info("=" * 60)
    app.logger.info("报销文件整理完成")
    app.logger.info("=" * 60)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
