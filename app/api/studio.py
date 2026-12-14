"""极简跨平台一键发布台 (/studio) 后端接口：平台状态、媒体浏览、原名上传、本地 VLM 看片写钩子文案与一键发布。"""
from __future__ import annotations

import asyncio
import base64
from datetime import datetime
import hashlib
import json
import mimetypes
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import Any
from urllib.parse import quote
import uuid

from fastapi import APIRouter, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import HTMLResponse, StreamingResponse
import httpx
from pydantic import BaseModel
from sqlmodel import select

from app import runtime as app_runtime
from app.db import get_session
from app.models import DouyinAccount, PublishTask
from app.platforms.xhs import has_creator_cookies
from app.progress_hub import run_in_io_pool
from . import publishing

router = APIRouter()

FFMPEG_BIN = "/Users/ovo/.local/bin/ffmpeg"
FFPROBE_BIN = "/Users/ovo/.local/bin/ffprobe"
DESKTOP_DIR = Path("/Users/ovo/Desktop")
OUTPUTS_DIR = DESKTOP_DIR / "未命名文件夹"
DOWNLOADS_DIR = Path("/Users/ovo/Downloads")
AURA_KIT_DIR = Path("/Users/ovo/Desktop/ANT/aura-moments-kit")
DATA_DIR = Path("/Users/ovo/Desktop/ANT/creatorhub/data")
UPLOAD_DIR = DATA_DIR / "uploads"
THUMBS_DIR = DATA_DIR / "studio_thumbs"
HIDDEN_MEDIA_FILE = DATA_DIR / "studio_hidden_media.json"
MOMENTS_STAGING_DIR = Path("/Users/ovo/Desktop/待发朋友圈素材")

ALLOWED_MEDIA_ROOTS = (
    OUTPUTS_DIR.resolve(),
    DESKTOP_DIR.resolve(),
    DOWNLOADS_DIR.resolve(),
    AURA_KIT_DIR.resolve(),
    DATA_DIR.resolve(),
    MOMENTS_STAGING_DIR.resolve(),
)

VIDEO_EXTS = frozenset({".mp4", ".mov", ".m4v", ".webm"})
IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
SKIP_SUFFIXES = frozenset({".crdownload", ".download", ".part", ".tmp"})

_UUID_HEX_RE = re.compile(r"^[0-9a-f]{24,}$", re.IGNORECASE)
_UUID_IN_TEXT_RE = re.compile(r"\b[0-9a-f]{24,}\b", re.IGNORECASE)
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_MEDIA_TECH_SUFFIX_RE = re.compile(
    r"(?:^|[_\-\s]+)(?:2160p|1440p|1080p|720p|4k|8k|60fps|30fps|120fps|1080p60|720p60|60帧|30帧|120帧|hdr|prores|hevc)(?=[_\-\s]|$)",
    re.IGNORECASE,
)
_FALLBACK_COPY_MARKERS: tuple[str, ...] = (
    "本地大模型暂未就绪",
    "请先点击「智能写文案」",
    "点击右上角「智能写文案」重试",
)
_PLATFORM_TITLE_LIMITS: dict[str, int] = {
    "xhs": 20,
    "douyin": 30,
    "bilibili": 80,
    "youtube": 100,
}

LOCAL_LLM_ENDPOINTS: tuple[str, ...] = (
    "http://127.0.0.1:18888",
    "http://127.0.0.1:8000",
    "http://127.0.0.1:1234",
)
PREFERRED_VLM_MODELS: tuple[str, ...] = (
    "Qwen4-35B-A3B-oQ6e-mtp:qwen4-fast",
    "Qwen4-35B-A3B-oQ4e-mtp:qwen4-fast",
    "Qwen4-35B-A3B-oQ6e-mtp",
    "Qwen4-35B-A3B-oQ4e-mtp",
    "Qwen3.8-Flash-Next-Uncensored-oQ4e-100K-MTP",
)
_SMART_COPY_CACHE: dict[str, dict[str, Any]] = {}

PLATFORMS: tuple[dict[str, str], ...] = (
    {"key": "twitter", "label": "X", "btn": "一键发布 X", "login_url": "/api/login/twitter/start"},
    {"key": "douyin", "label": "抖音", "btn": "一键发布 抖音", "login_url": "/api/login/creator/start"},
    {"key": "bilibili", "label": "B站", "btn": "一键发布 B站", "login_url": "/api/login/bilibili/start"},
    {"key": "xhs", "label": "小红书", "btn": "一键发布 小红书", "login_url": "/api/login/xhs-creator/start"},
    {"key": "tiktok", "label": "TikTok", "btn": "一键发布 TikTok", "login_url": "/api/login/tiktok/start"},
    {"key": "youtube", "label": "YouTube", "btn": "一键发布 YouTube", "login_url": "/api/login/youtube/start"},
)
_PLATFORM_MAP = {p["key"]: p for p in PLATFORMS}


class SmartCopyIn(BaseModel):
    path: str = ""
    name: str = ""
    platform: str = ""
    refresh: bool = False


class QuickPublishIn(BaseModel):
    platform: str
    media_path: str = ""
    media_type: str = "video"
    title: str = ""
    desc: str = ""
    topics: str = ""


class MediaRemoveIn(BaseModel):
    path: str


class PublishAllIn(BaseModel):
    media_path: str = ""
    media_type: str = "video"
    title: str = ""
    desc: str = ""
    topics: str = ""
    platforms: list[str] | None = None


_BATCH_PUBLISH_STATE: dict[str, Any] | None = None
_BATCH_TASK: asyncio.Task | None = None


def _load_hidden_media() -> set[str]:
    if not HIDDEN_MEDIA_FILE.is_file():
        return set()
    try:
        data = json.loads(HIDDEN_MEDIA_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {str(x) for x in data if str(x).strip()}
    except Exception:
        pass
    return set()


def _save_hidden_media(paths: set[str]) -> None:
    HIDDEN_MEDIA_FILE.parent.mkdir(parents=True, exist_ok=True)
    HIDDEN_MEDIA_FILE.write_text(
        json.dumps(sorted(paths), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def _resolve_bin(preferred: str, fallback: str) -> str:
    return preferred if Path(preferred).is_file() else (shutil.which(fallback) or fallback)


def _is_within_allowed_roots(resolved: Path) -> bool:
    for root in ALLOWED_MEDIA_ROOTS:
        try:
            resolved.relative_to(root)
            return True
        except ValueError:
            continue
    return False


def _validate_media_path(raw_path: str) -> Path:
    text = str(raw_path or "").strip()
    if not text:
        raise HTTPException(400, "缺少媒体路径参数")
    resolved = Path(text).expanduser().resolve()
    if not _is_within_allowed_roots(resolved):
        raise HTTPException(403, "路径不在允许的媒体目录范围内")
    if not resolved.is_file():
        raise HTTPException(404, f"文件不存在: {resolved.name}")
    return resolved


def _is_uuid_stem(name_or_path: str) -> bool:
    stem = Path(name_or_path).stem.strip()
    return bool(_UUID_HEX_RE.fullmatch(stem))


def _format_display_name(entry_name: str, media_type: str, size_mb: float) -> str:
    stem = Path(entry_name).stem.strip()
    if _UUID_HEX_RE.fullmatch(stem):
        kind = "视频" if media_type == "video" else "图片"
        return f"本地上传{kind} ({size_mb} MB)"
    cleaned = re.sub(r"^(douyin|xhs|bilibili|tiktok|youtube)_", "", stem, flags=re.IGNORECASE).strip()
    return cleaned or entry_name


def _sanitize_upload_filename(raw_name: str) -> str:
    base = Path(str(raw_name or "").replace("\\", "/")).name
    base = re.sub(r"[\x00-\x1f<>:\"/\\|?*]+", "_", base).strip(" .")
    if not base:
        return "uploaded_media.mp4"
    stem = Path(base).stem[:96].strip() or "uploaded_media"
    ext = Path(base).suffix.lower()[:12]
    if _UUID_HEX_RE.fullmatch(stem):
        stem = "上传视频" if ext in VIDEO_EXTS else "上传素材"
    return f"{stem}{ext}"


def _write_chunk(handle, data: bytes) -> None:
    handle.write(data)


def _ensure_video_thumb(video_path: Path, mtime: float) -> Path | None:
    THUMBS_DIR.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1(f"{video_path}:{mtime:.3f}".encode("utf-8")).hexdigest()[:12]
    thumb = THUMBS_DIR / f"{key}.jpg"
    if thumb.is_file() and thumb.stat().st_size > 0:
        return thumb
    ffmpeg = _resolve_bin(FFMPEG_BIN, "ffmpeg")
    for seek in ("1.2", "0.1"):
        try:
            res = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-ss",
                    seek,
                    "-i",
                    str(video_path),
                    "-vframes",
                    "1",
                    "-vf",
                    "scale=640:-2",
                    "-q:v",
                    "4",
                    str(thumb),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=12,
                check=False,
            )
            if res.returncode == 0 and thumb.is_file() and thumb.stat().st_size > 0:
                return thumb
        except Exception:
            continue
    return None


def _account_has_credentials(acc: DouyinAccount) -> bool:
    if acc.platform == "douyin":
        try:
            from app.platforms.douyin.open_cli import read_account_cli_meta

            cli_ok = bool(
                acc.id
                and read_account_cli_meta(
                    Path(app_runtime.cfg.db_path).expanduser().resolve().parent,
                    acc.id,
                ).get("logged_in")
            )
        except Exception:
            cli_ok = False
        return bool(acc.creator_storage_state or acc.storage_state or acc.cookie or cli_ok)
    if acc.platform == "xhs":
        return bool(acc.creator_storage_state or has_creator_cookies(acc.storage_state))
    return bool(acc.creator_storage_state or acc.storage_state or acc.cookie)


def _pick_active_account(accounts: list[DouyinAccount], platform: str) -> DouyinAccount | None:
    candidates = [
        a
        for a in accounts
        if a.platform == platform
        and a.status == "active"
        and str(a.account_role or "hybrid").strip().lower() != "crawler"
        and _account_has_credentials(a)
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda a: (0 if str(a.account_role or "").lower() == "publish" else 1, a.id or 0))
    return candidates[0]


def _pick_existing_account_for_relogin(accounts: list[DouyinAccount], platform: str) -> DouyinAccount | None:
    candidates = [
        a
        for a in accounts
        if a.platform == platform
        and str(a.account_role or "hybrid").strip().lower() != "crawler"
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda a: (0 if str(a.account_role or "").lower() == "publish" else 1, a.id or 0))
    return candidates[0]


def _scan_media_items() -> list[dict[str, Any]]:
    hidden = _load_hidden_media()
    scan_dirs: list[tuple[Path, str]] = [
        (OUTPUTS_DIR, "作品成品"),
        (DESKTOP_DIR, "桌面"),
        (DOWNLOADS_DIR, "下载"),
        (UPLOAD_DIR, "本地上传"),
        (AURA_KIT_DIR / "videos", "AURA 视频"),
        (AURA_KIT_DIR / "images", "AURA 图库"),
    ]
    seen: set[Path] = set()
    items: list[dict[str, Any]] = []

    for folder, source_label in scan_dirs:
        if not folder.is_dir():
            continue
        try:
            entries = list(folder.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.name.startswith(".") or not entry.is_file():
                continue
            ext = entry.suffix.lower()
            if ext in SKIP_SUFFIXES:
                continue
            if ext in VIDEO_EXTS:
                media_type = "video"
            elif ext in IMAGE_EXTS:
                media_type = "images"
            else:
                continue
            try:
                resolved = entry.resolve()
                if str(resolved) in hidden or resolved in seen:
                    continue
                stat = resolved.stat()
                if stat.st_size <= 0:
                    continue
                seen.add(resolved)
            except OSError:
                continue

            size_mb = round(stat.st_size / (1024 * 1024), 1)
            encoded_path = quote(str(resolved), safe="")
            media_url = f"/api/studio/media?path={encoded_path}"
            if media_type == "video":
                thumb_file = _ensure_video_thumb(resolved, stat.st_mtime)
                thumb_url = (
                    f"/api/studio/media?path={quote(str(thumb_file.resolve()), safe='')}"
                    if thumb_file
                    else ""
                )
            else:
                thumb_url = media_url

            items.append(
                {
                    "id": hashlib.sha1(str(resolved).encode("utf-8")).hexdigest()[:12],
                    "path": str(resolved),
                    "name": entry.name,
                    "display_name": _format_display_name(entry.name, media_type, size_mb),
                    "source": source_label,
                    "media_type": media_type,
                    "size_mb": size_mb,
                    "mtime": stat.st_mtime,
                    "media_url": media_url,
                    "thumb_url": thumb_url,
                }
            )

    items.sort(key=lambda item: item["mtime"], reverse=True)
    return items[:60]


def _get_moments_staging() -> dict[str, Any]:
    files: list[str] = []
    if MOMENTS_STAGING_DIR.is_dir():
        try:
            files = sorted(
                f.name
                for f in MOMENTS_STAGING_DIR.iterdir()
                if not f.name.startswith(".") and f.is_file()
            )
        except OSError:
            files = []
    return {
        "dir": str(MOMENTS_STAGING_DIR),
        "count": len(files),
        "files": files,
    }


def _probe_video_duration(video_path: Path) -> float:
    ffprobe = _resolve_bin(FFPROBE_BIN, "ffprobe")
    try:
        res = subprocess.run(
            [
                ffprobe,
                "-v",
                "quiet",
                "-print_format",
                "json",
                "-show_format",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=6,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            data = json.loads(res.stdout)
            dur = float(data.get("format", {}).get("duration") or 0.0)
            if dur > 0:
                return dur
    except Exception:
        pass
    return 0.0


_OCR_SWIFT_SCRIPT = """import AppKit
import Foundation
import Vision

let dir = CommandLine.arguments[1]
let files = (try? FileManager.default.contentsOfDirectory(atPath: dir).sorted()) ?? []
for name in files where name.hasSuffix(".jpg") {
    let url = URL(fileURLWithPath: dir).appendingPathComponent(name)
    guard let img = NSImage(contentsOf: url),
          let cg = img.cgImage(forProposedRect: nil, context: nil, hints: nil) else { continue }
    let req = VNRecognizeTextRequest()
    req.recognitionLevel = .accurate
    req.recognitionLanguages = ["zh-Hans", "en-US"]
    req.usesLanguageCorrection = true
    let handler = VNImageRequestHandler(cgImage: cg, options: [:])
    try? handler.perform([req])
    let lines = (req.results ?? []).compactMap { $0.topCandidates(1).first?.string.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }
    if !lines.isEmpty {
        print(lines.joined(separator: " | "))
    }
}
"""


def _ocr_frame_paths_macos(td_path: Path) -> list[str]:
    if sys.platform != "darwin":
        return []
    swift_bin = "/usr/bin/swift"
    if not Path(swift_bin).is_file():
        return []
    script_path = td_path / "_ocr.swift"
    try:
        script_path.write_text(_OCR_SWIFT_SCRIPT, encoding="utf-8")
        res = subprocess.run(
            [swift_bin, str(script_path), str(td_path)],
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if res.returncode != 0 or not res.stdout:
            return []
        lines: list[str] = []
        total_chars = 0
        for raw in res.stdout.splitlines():
            clean = re.sub(r"\s+", " ", raw).strip()
            if not clean or (lines and lines[-1] == clean):
                continue
            if total_chars + len(clean) > 900:
                break
            lines.append(clean)
            total_chars += len(clean)
        return lines
    except Exception:
        return []


def _extract_media_visual_context(media_path: Path) -> tuple[list[str], list[str]]:
    ffmpeg = _resolve_bin(FFMPEG_BIN, "ffmpeg")
    ext = media_path.suffix.lower()
    frames: list[str] = []

    with tempfile.TemporaryDirectory(prefix="studio_vlm_") as td:
        td_path = Path(td)
        if ext in IMAGE_EXTS:
            out = td_path / "img.jpg"
            res = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-i",
                    str(media_path),
                    "-vf",
                    "scale='min(960,iw)':-2",
                    "-q:v",
                    "4",
                    str(out),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
                check=False,
            )
            ocr_lines: list[str] = []
            if res.returncode == 0 and out.is_file() and out.stat().st_size > 0:
                frames.append(base64.b64encode(out.read_bytes()).decode("ascii"))
                ocr_lines = _ocr_frame_paths_macos(td_path)
            elif media_path.stat().st_size < 3 * 1024 * 1024:
                frames.append(base64.b64encode(media_path.read_bytes()).decode("ascii"))
            return frames, ocr_lines

        dur = _probe_video_duration(media_path)
        if dur >= 4.0:
            ratios = (0.04, 0.14, 0.24, 0.34, 0.44, 0.54, 0.64, 0.74, 0.84, 0.94)
            timestamps = [max(0.2, min(dur - 0.3, dur * r)) for r in ratios]
        elif dur > 0.6:
            timestamps = [max(0.1, dur * 0.2), max(0.2, dur * 0.7)]
        else:
            timestamps = [0.2, 2.0, 5.0]

        saved_paths: list[Path] = []
        for idx, ts in enumerate(timestamps):
            out = td_path / f"f{idx:02d}.jpg"
            res = subprocess.run(
                [
                    ffmpeg,
                    "-y",
                    "-ss",
                    f"{ts:.2f}",
                    "-i",
                    str(media_path),
                    "-vframes",
                    "1",
                    "-vf",
                    "scale=960:-2",
                    "-q:v",
                    "4",
                    str(out),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=12,
                check=False,
            )
            if res.returncode == 0 and out.is_file() and out.stat().st_size > 0:
                saved_paths.append(out)

        ocr_lines = _ocr_frame_paths_macos(td_path) if saved_paths else []
        if len(saved_paths) >= 10:
            pick_indices = (0, 2, 4, 6, 8, 9)
        elif len(saved_paths) > 6:
            step = (len(saved_paths) - 1) / 5.0
            pick_indices = tuple(sorted({round(i * step) for i in range(6)}))
        else:
            pick_indices = tuple(range(len(saved_paths)))

        for i in pick_indices:
            frames.append(base64.b64encode(saved_paths[i].read_bytes()).decode("ascii"))
        return frames, ocr_lines


def _extract_media_frames_b64(media_path: Path) -> list[str]:
    frames, _ = _extract_media_visual_context(media_path)
    return frames


def _clean_media_name_hint(raw_name: str) -> str:
    if not raw_name or _is_uuid_stem(raw_name):
        return ""
    stem = re.sub(r"^(douyin|xhs|bilibili|tiktok|youtube)_", "", Path(raw_name).stem, flags=re.IGNORECASE)
    stem = _MEDIA_TECH_SUFFIX_RE.sub("", stem)
    return re.sub(r"\s+", " ", stem.replace("_", " ")).strip()


def _validate_publish_copy(title: str, desc: str) -> None:
    if not title and not desc:
        raise HTTPException(422, "文案为空，请先点击「智能写文案」生成文案后再发布")
    if _UUID_IN_TEXT_RE.search(title) or _UUID_IN_TEXT_RE.search(desc):
        raise HTTPException(422, "检测到标题或正文包含随机文件名乱码，请先点击「智能写文案」生成正文后再发布")
    combined = f"{title}\n{desc}"
    if any(marker in combined for marker in _FALLBACK_COPY_MARKERS):
        raise HTTPException(422, "当前文案为大模型未就绪提示，请点击「智能写文案」成功生成后再发布")


def _fit_platform_title(title: str, platform: str) -> str:
    text = title.strip()
    limit = _PLATFORM_TITLE_LIMITS.get(platform)
    if not limit or len(text) <= limit:
        return text
    clipped = text[:limit].rstrip()
    for sep in ("，", "。", "、", "：", "；", "！", "？", ",", " "):
        pos = clipped.rfind(sep)
        if pos >= max(8, limit // 2):
            clipped = clipped[:pos].rstrip("，。、：；！？, ")
            break
    return clipped.rstrip("，。、：；！？, ") or text[:limit].rstrip()


async def _discover_local_vlm() -> tuple[str, str] | None:
    async with httpx.AsyncClient(trust_env=False, timeout=2.0) as client:
        for base_url in LOCAL_LLM_ENDPOINTS:
            try:
                resp = await client.get(f"{base_url}/v1/models")
                if resp.status_code != 200:
                    continue
                models = [
                    m for m in (resp.json().get("data") or [])
                    if m.get("id") and "embed" not in str(m.get("id")).lower()
                ]
                ids = [str(m.get("id") or "").strip() for m in models]
                if not ids:
                    continue
                for mid in ids:
                    low = mid.lower()
                    if "qwen4" in low and "fast" in low:
                        return base_url, mid
                for mid in ids:
                    low = mid.lower()
                    if "qwen4" in low and not low.endswith((":qwen4-xhigh", ":qwen4-agent")):
                        return base_url, mid
                for pref in PREFERRED_VLM_MODELS:
                    if pref in ids:
                        return base_url, pref
                for m in models:
                    if str(m.get("model_type") or "").lower() == "vlm":
                        return base_url, str(m["id"]).strip()
                return base_url, ids[0]
            except Exception:
                continue
    return None


def _parse_vlm_copy_json(raw_text: str) -> dict[str, str] | None:
    cleaned = _THINK_BLOCK_RE.sub("", raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()

    parsed: dict[str, Any] | None = None
    try:
        obj = json.loads(cleaned)
        if isinstance(obj, dict):
            parsed = obj
    except Exception:
        match = re.search(r"\{.*\}", cleaned, re.DOTALL)
        if match:
            try:
                obj = json.loads(match.group(0))
                if isinstance(obj, dict):
                    parsed = obj
            except Exception:
                parsed = None
    if not parsed:
        return None

    title = str(parsed.get("title") or "").strip()
    desc = str(parsed.get("desc") or "").strip()
    raw_topics = parsed.get("topics") or ""
    if isinstance(raw_topics, list):
        raw_parts = [str(x).strip().lstrip("#") for x in raw_topics]
    else:
        raw_parts = [part.strip().lstrip("#") for part in str(raw_topics).replace("，", ",").split(",")]
    deduped_topics: list[str] = []
    seen_topics: set[str] = set()
    for part in raw_parts:
        if not part or part in seen_topics:
            continue
        seen_topics.add(part)
        deduped_topics.append(part)
        if len(deduped_topics) >= 5:
            break
    topics = ",".join(deduped_topics)
    if not title or not desc:
        return None
    if _UUID_IN_TEXT_RE.search(title) or _UUID_IN_TEXT_RE.search(desc):
        return None
    return {
        "title": title[:60],
        "desc": desc[:500],
        "topics": topics[:120],
    }


async def _generate_copy_with_local_vlm(
    *,
    media_path: Path | None,
    raw_name: str,
    platform: str,
    refresh: bool,
) -> dict[str, Any]:
    found = await _discover_local_vlm()
    if not found:
        raise RuntimeError("未检测到运行中的本地大模型服务（18888 / 8000 / 1234）")

    base_url, model_id = found
    frames: list[str] = []
    ocr_lines: list[str] = []
    if media_path is not None and media_path.is_file():
        frames, ocr_lines = await asyncio.to_thread(_extract_media_visual_context, media_path)

    name_hint = _clean_media_name_hint(raw_name)
    now_year = datetime.now().year

    system_prompt = (
        "你是一位深谙短视频、X 与小红书算法传播规律的资深内容总监，同时具备严谨的科学/数学事实核查意识。\n"
        "你的任务是结合视频多帧真实画面、画面字幕线索与主题信息，写出让人一眼停下来、并愿意看到底的高完播率文案。\n"
        "硬性要求：\n"
        "1. title（14-20字强钩子标题，务必不超过20字以完整适配小红书与各平台）：用反常识、认知差或精准悬念作为开头钩子。\n"
        "2. desc（60-120字精炼正文，2-3句话）：紧扣画面与字幕故事线里的核心价值或转折，最后留一个克制自然的完播牵引或互动问题。\n"
        "3. topics（3-5个精准话题，英文逗号分隔，绝对不要带 # 号，不超过5个）。\n"
        "4. 事实零错误红线：\n"
        "   - 计算距今年数时严格以传入的当前年份为准（例如 1859 年至 2026 年为 167 年，不要算错）；\n"
        "   - 严禁把画面中出现的运算结果或公式数值（如 1601、1681 等）误当作历史年份；\n"
        "   - 严格区分直觉比喻与数学术语（例如黎曼猜想的非平凡零点位于「实部为 1/2 的临界线」，不要误写成「压缩在一条曲线上」）；\n"
        "   - 优先紧扣字幕与画面呈现的真实故事主线，严禁把悬赏金额或范围数字张冠李戴，不确定的具体数字宁可不写。\n"
        "5. 严格禁止输出哈希乱码、分辨率/帧率后缀（如 1080p60、60帧、4K）、机器水词（绝不能出现“简单记录这一刻”“值得慢下来看一遍”“分享一个视频”等空话），禁止堆砌 Emoji。\n"
        "6. 只输出单个标准 JSON 对象：{\"title\":\"...\",\"desc\":\"...\",\"topics\":\"...\"}，不要输出解释或 Markdown 代码块。"
    )

    hint_line = f"素材主题线索：{name_hint}" if name_hint else "无有效文件名线索，请完全依据传入的画面内容判断主题。"
    plat_line = f"目标发布平台侧重：{platform}" if platform else "适配主流短视频与社媒平台（X / 抖音 / B站 / 小红书 / TikTok / YouTube）"
    year_line = f"当前年份：{now_year}年"
    ocr_line = (
        "画面按时间顺序识别到的字幕与关键词（可能含少量识别字符误差，请结合画面纠正）：\n"
        + "\n".join(f"- {ln}" for ln in ocr_lines)
        if ocr_lines
        else ""
    )
    refresh_line = "请务必换一个与之前截然不同的锐利切入角度写全新钩子。" if refresh else ""
    user_text = "\n".join(
        part
        for part in (
            hint_line,
            plat_line,
            year_line,
            ocr_line,
            f"已截取 {len(frames)} 帧真实画面，请仔细观察画面里的图形、文案与情绪，严格核对数字与事实后直接输出 JSON。{refresh_line}",
        )
        if part
    ).strip()

    content_parts: list[dict[str, Any]] = [{"type": "text", "text": user_text}]
    for b64 in frames:
        content_parts.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})

    payload = {
        "model": model_id,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": content_parts if frames else user_text},
        ],
        "temperature": 0.85 if refresh else 0.65,
        "max_tokens": 1200,
    }

    async with httpx.AsyncClient(trust_env=False, timeout=50.0) as client:
        resp = await client.post(
            f"{base_url}/v1/chat/completions",
            headers={"Authorization": "Bearer local", "Content-Type": "application/json"},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()

    raw_reply = str(((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    parsed = _parse_vlm_copy_json(raw_reply)
    if not parsed:
        raise RuntimeError(f"本地大模型输出未通过格式校验: {raw_reply[:120]}")

    return {
        **parsed,
        "source": "local_vlm",
        "model": model_id,
        "frames_used": len(frames),
    }


def _fallback_smart_copy(path_str: str, name_str: str, warning: str = "") -> dict[str, Any]:
    raw_stem = Path(name_str or path_str).stem
    haystack = f"{path_str} {raw_stem}".lower()

    if "傲慢与偏见" in path_str or "傲慢与偏见" in raw_stem:
        base = {
            "title": "成年人最高级的爱，是肯为你放下体面与偏见。",
            "desc": "《傲慢与偏见》最狠的一刀从来不是误会，而是两个骄傲的人怎么亲手拆掉防备。\n\n看到最后那句反转，你才会明白为什么这部电影被偏爱了二十年。",
            "topics": "傲慢与偏见,电影解读,高分电影,情感成长",
        }
    elif "长期主义" in path_str or "复利" in raw_stem:
        base = {
            "title": "为什么99%的人，熬不过长期主义的前半程？",
            "desc": "大多数人不是败给了能力，而是把复利曲线最平缓的那几年误以为毫无回报。\n\n看完这段极简动画里的那条拐点曲线，你会重新审视自己正在坚持的事。",
            "topics": "长期主义,复利思维,个人成长,极简动画",
        }
    elif any(k in haystack for k in ("perfume", "香水", "store")):
        base = {
            "title": "不撞香的体面，从来不是靠高价标签堆出来的。",
            "desc": "克制的瓶身线条与清透层次，让日常质感留在抬手之间。\n在线甄选：https://jenmenxu-ctrl.github.io/aura-store/",
            "topics": "AURA,小众香氛,质感生活",
        }
    elif any(k in haystack for k in ("med", "素白", "医美", "korea", "porcelain", "wabi")):
        base = {
            "title": "克制审美，才是耐看高级感的真正起点。",
            "desc": "还原原生骨相与清透肌肤质感，少即是多。\n了解素白：https://jenmenxu-ctrl.github.io/aura-med/",
            "topics": "AURA素白,质感美学,轻医美",
        }
    else:
        title_text = "视频已就绪，请先点击「智能写文案」"
        clean = _clean_media_name_hint(raw_stem)
        if clean:
            title_text = clean[:32]
        base = {
            "title": title_text,
            "desc": "本地大模型暂未就绪，请确认本地模型控制台已启动后点击右上角「智能写文案」重试。",
            "topics": "精选视频,干货分享",
        }

    return {
        **base,
        "source": "fallback",
        "model": "",
        "frames_used": 0,
        "warning": warning,
    }


@router.get("/studio", response_class=HTMLResponse)
async def studio_page():
    html_path = app_runtime.WEB_DIR / "studio.html"
    if not html_path.is_file():
        raise HTTPException(404, "studio.html 不存在")
    html = html_path.read_text(encoding="utf-8")
    for asset in ("studio.css", "studio.js"):
        asset_path = app_runtime.WEB_DIR / asset
        if asset_path.is_file():
            ver = int(asset_path.stat().st_mtime)
            html = html.replace(f"/static/{asset}", f"/static/{asset}?v={ver}")
    return HTMLResponse(
        html,
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


@router.get("/api/studio/overview")
async def studio_overview():
    with get_session() as s:
        accounts = list(s.exec(select(DouyinAccount)).all())
        task_rows = list(
            s.exec(
                select(PublishTask)
                .where(PublishTask.archived == False)  # noqa: E712
                .order_by(PublishTask.id.desc())
                .limit(12)
            ).all()
        )

    platform_items: list[dict[str, Any]] = []
    for meta in PLATFORMS:
        acc = _pick_active_account(accounts, meta["key"])
        fallback_acc = None if acc is not None else _pick_existing_account_for_relogin(accounts, meta["key"])
        login_url = (
            f"/api/accounts/{fallback_acc.id}/relogin/start?scope=auto"
            if fallback_acc and fallback_acc.id
            else meta["login_url"]
        )
        platform_items.append(
            {
                "key": meta["key"],
                "label": meta["label"],
                "btn": meta["btn"],
                "login_url": login_url,
                "logged_in": acc is not None,
                "account_id": acc.id if acc else (fallback_acc.id if fallback_acc else None),
                "nickname": (acc.nickname or f"账号#{acc.id}") if acc else "",
                "status": "ready" if acc else "need_login",
            }
        )

    media_items = _scan_media_items()
    tasks = [publishing._publish_dict(t) for t in task_rows]
    return {
        "platforms": platform_items,
        "media": media_items,
        "tasks": tasks,
        "moments_staging": _get_moments_staging(),
        "batch": _BATCH_PUBLISH_STATE,
    }


@router.post("/api/studio/upload")
async def studio_upload(files: list[UploadFile] = File(...)):
    """保留原文件名上传本地视频或图片，绝不改成随机哈希乱码。"""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    saved = []
    for f in files:
        safe_name = _sanitize_upload_filename(f.filename or "")
        stem = Path(safe_name).stem
        ext = Path(safe_name).suffix
        dest = UPLOAD_DIR / safe_name
        idx = 2
        while dest.exists():
            dest = UPLOAD_DIR / f"{stem}_{idx}{ext}"
            idx += 1
        with open(dest, "wb") as out:
            while chunk := await f.read(1 << 20):
                await run_in_io_pool(_write_chunk, out, chunk)
        saved.append({"path": str(dest.resolve()), "name": dest.name})
    return {"files": saved}


def _file_chunk_iter(file_path: Path, start: int, length: int, chunk_size: int = 1 << 18):
    with open(file_path, "rb") as fh:
        fh.seek(start)
        remaining = length
        while remaining > 0:
            chunk = fh.read(min(chunk_size, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


@router.api_route("/api/studio/media", methods=["GET", "HEAD"])
async def studio_media(path: str, request: Request):
    target = _validate_media_path(path)
    file_size = target.stat().st_size
    mime, _ = mimetypes.guess_type(str(target))
    if not mime:
        ext = target.suffix.lower()
        mime = "video/mp4" if ext in VIDEO_EXTS else "application/octet-stream"

    range_header = request.headers.get("range", "").strip()
    base_headers = {
        "Accept-Ranges": "bytes",
        "Cache-Control": "public, max-age=300",
    }

    if range_header.startswith("bytes="):
        spec = range_header[6:].split(",", 1)[0].strip()
        if "-" not in spec:
            raise HTTPException(416, "无效的 Range 请求")
        start_s, end_s = spec.split("-", 1)
        if not start_s and not end_s:
            raise HTTPException(416, "无效的 Range 请求")
        if start_s == "":
            suffix_len = int(end_s)
            start = max(0, file_size - suffix_len)
            end = file_size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else file_size - 1
        if start < 0 or start >= file_size or end < start:
            raise HTTPException(416, "Range 越界", headers={"Content-Range": f"bytes */{file_size}"})
        end = min(end, file_size - 1)
        content_len = end - start + 1
        headers = {
            **base_headers,
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Content-Length": str(content_len),
        }
        if request.method == "HEAD":
            return Response(status_code=206, headers=headers, media_type=mime)
        return StreamingResponse(
            _file_chunk_iter(target, start, content_len),
            status_code=206,
            headers=headers,
            media_type=mime,
        )

    headers = {
        **base_headers,
        "Content-Length": str(file_size),
    }
    if request.method == "HEAD":
        return Response(status_code=200, headers=headers, media_type=mime)
    return StreamingResponse(
        _file_chunk_iter(target, 0, file_size),
        status_code=200,
        headers=headers,
        media_type=mime,
    )


@router.post("/api/studio/smart-copy")
async def studio_smart_copy(body: SmartCopyIn):
    media_path: Path | None = None
    cache_key = ""
    if body.path.strip():
        media_path = _validate_media_path(body.path)
        mtime = media_path.stat().st_mtime
        cache_key = f"{media_path}:{mtime:.3f}:{body.platform.strip().lower()}"
        if not body.refresh and cache_key in _SMART_COPY_CACHE:
            return {**_SMART_COPY_CACHE[cache_key], "cached": True}

    try:
        result = await _generate_copy_with_local_vlm(
            media_path=media_path,
            raw_name=body.name or (media_path.name if media_path else ""),
            platform=body.platform.strip(),
            refresh=bool(body.refresh),
        )
        if cache_key:
            _SMART_COPY_CACHE[cache_key] = result
        return result
    except Exception as exc:
        return _fallback_smart_copy(
            str(media_path or body.path),
            body.name or (media_path.name if media_path else ""),
            warning=str(exc),
        )


@router.post("/api/studio/quick-publish")
async def studio_quick_publish(body: QuickPublishIn, request: Request):
    platform = str(body.platform or "").strip().lower()
    title_clean = body.title.strip()
    desc_clean = body.desc.strip()

    _validate_publish_copy(title_clean, desc_clean)

    if platform == "wechat_moments":
        media_file = _validate_media_path(body.media_path) if body.media_path else None
        text = "\n".join(p for p in (title_clean, desc_clean) if p).strip()
        if text:
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
        MOMENTS_STAGING_DIR.mkdir(parents=True, exist_ok=True)
        for existing in list(MOMENTS_STAGING_DIR.iterdir()):
            if existing.is_file() and not existing.name.startswith("."):
                existing.unlink(missing_ok=True)
        if media_file is not None:
            shutil.copy2(media_file, MOMENTS_STAGING_DIR / media_file.name)
        subprocess.run(
            ["osascript", "-e", 'tell application "WeChat" to activate'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        return {
            "ok": True,
            "platform": "wechat_moments",
            "mode": "staged",
            "message": "文案已复制，素材已放进桌面「待发朋友圈素材」并已切出微信",
            "moments_staging": _get_moments_staging(),
        }

    meta = _PLATFORM_MAP.get(platform)
    if not meta:
        raise HTTPException(422, f"不支持的发布平台: {platform}")

    with get_session() as s:
        accounts = list(s.exec(select(DouyinAccount)).all())
    acc = _pick_active_account(accounts, platform)
    if acc is None:
        fallback_acc = _pick_existing_account_for_relogin(accounts, platform)
        login_url = (
            f"/api/accounts/{fallback_acc.id}/relogin/start?scope=auto"
            if fallback_acc and fallback_acc.id
            else meta["login_url"]
        )
        return {
            "ok": False,
            "need_login": True,
            "platform": platform,
            "login_url": login_url,
            "error": f"请先扫码登录{meta['label']}账号",
        }

    media_paths: list[str] = []
    if body.media_path.strip():
        resolved_media = _validate_media_path(body.media_path)
        media_paths = [str(resolved_media)]
        inferred_type = "video" if resolved_media.suffix.lower() in VIDEO_EXTS else "images"
    else:
        inferred_type = "video" if body.media_type == "video" else "images"

    pub_in = publishing.PublishIn(
        account_id=acc.id,
        media_type=inferred_type,
        title=_fit_platform_title(title_clean, platform),
        desc=desc_clean,
        topics=body.topics.strip(),
        media_paths=media_paths,
        publish_action="publish",
        visibility="public",
    )
    created = await publishing.add_publish(pub_in, request=request)
    tid = created["id"]
    run_res = await publishing.run_publish(tid, close_open_browser=False, async_mode=True)
    return {
        "ok": bool(run_res.get("ok", True)),
        "task_id": tid,
        "platform": platform,
        "account_nickname": acc.nickname or f"账号#{acc.id}",
        "status": "running" if run_res.get("ok") else created.get("status", "pending"),
        "run": run_res,
        "task": created,
    }


@router.post("/api/studio/clear-moments-staging")
async def studio_clear_moments_staging():
    cleared = 0
    if MOMENTS_STAGING_DIR.is_dir():
        for existing in list(MOMENTS_STAGING_DIR.iterdir()):
            if existing.is_file() and not existing.name.startswith("."):
                existing.unlink(missing_ok=True)
                cleared += 1
    return {
        "ok": True,
        "cleared": cleared,
        "moments_staging": _get_moments_staging(),
    }


@router.post("/api/studio/media/remove")
async def studio_remove_media(body: MediaRemoveIn):
    resolved = _validate_media_path(body.path)
    upload_root = UPLOAD_DIR.resolve()
    deleted_file = False
    try:
        resolved.relative_to(upload_root)
        is_upload = True
    except ValueError:
        is_upload = False

    if is_upload:
        resolved.unlink(missing_ok=True)
        deleted_file = True
    else:
        hidden = _load_hidden_media()
        hidden.add(str(resolved))
        _save_hidden_media(hidden)

    prefix = f"{resolved}:"
    for key in [k for k in _SMART_COPY_CACHE if k.startswith(prefix)]:
        _SMART_COPY_CACHE.pop(key, None)

    return {
        "ok": True,
        "removed": str(resolved),
        "deleted_file": deleted_file,
    }


async def _run_publish_all_batch(
    batch_id: str,
    targets: list[dict[str, Any]],
    *,
    media_paths: list[str],
    media_type: str,
    title: str,
    desc: str,
    topics: str,
) -> None:
    global _BATCH_PUBLISH_STATE, _BATCH_TASK
    state = _BATCH_PUBLISH_STATE
    if not state or state.get("batch_id") != batch_id:
        return

    try:
        for idx, item in enumerate(state["items"]):
            plat = item["platform"]
            acc_id = item["account_id"]
            state["current_platform"] = plat
            state["current_label"] = item["label"]
            item["status"] = "running"
            item["live_stage"] = f"正在准备提交到 {item['label']}…"

            try:
                eff_title = _fit_platform_title(title, plat)
                pub_in = publishing.PublishIn(
                    account_id=acc_id,
                    media_type=media_type,
                    title=eff_title,
                    desc=desc,
                    topics=topics,
                    media_paths=media_paths,
                    publish_action="publish",
                    visibility="public",
                )
                created = await publishing.add_publish(pub_in, request=None)
                tid = created["id"]
                item["task_id"] = tid

                run_res: dict[str, Any] = {}
                for _attempt in range(15):
                    run_res = await publishing.run_publish(
                        tid, close_open_browser=False, async_mode=True
                    )
                    if run_res.get("ok") or run_res.get("blocked_by") != "publish_busy":
                        break
                    item["live_stage"] = "等待上一平台释放浏览器窗口…"
                    await asyncio.sleep(2.0)

                if not run_res.get("ok"):
                    item["status"] = "failed"
                    item["error"] = str(run_res.get("error") or "启动发布失败")
                    state["completed"] += 1
                    state["failed"] += 1
                    continue

                # 轮询单平台任务直至终态（最长 480 秒）
                terminal = False
                for _poll in range(160):
                    await asyncio.sleep(3.0)
                    with get_session() as s:
                        t_row = s.get(PublishTask, tid)
                        if t_row is None:
                            item["status"] = "failed"
                            item["error"] = "任务记录丢失"
                            state["completed"] += 1
                            state["failed"] += 1
                            terminal = True
                            break
                        t_dict = publishing._publish_dict(t_row)
                    item["live_stage"] = t_dict.get("live_stage") or ""
                    item["result_url"] = t_dict.get("result_url") or ""
                    item["error"] = t_dict.get("error") or ""
                    t_status = t_dict.get("status")
                    if t_status == "done":
                        item["status"] = "done"
                        state["completed"] += 1
                        state["succeeded"] += 1
                        terminal = True
                        break
                    if t_status in ("failed", "uncertain", "canceled"):
                        item["status"] = t_status
                        state["completed"] += 1
                        state["failed"] += 1
                        terminal = True
                        break
                if not terminal:
                    item["status"] = "timeout"
                    item["error"] = "等待超时（480 秒）"
                    state["completed"] += 1
                    state["failed"] += 1
            except Exception as exc:
                item["status"] = "failed"
                item["error"] = str(exc)
                state["completed"] += 1
                state["failed"] += 1

            if idx < len(state["items"]) - 1:
                await asyncio.sleep(3.0)
    finally:
        if _BATCH_PUBLISH_STATE and _BATCH_PUBLISH_STATE.get("batch_id") == batch_id:
            _BATCH_PUBLISH_STATE["running"] = False
            _BATCH_PUBLISH_STATE["current_platform"] = ""
            _BATCH_PUBLISH_STATE["current_label"] = ""
        _BATCH_TASK = None


@router.post("/api/studio/publish-all")
async def studio_publish_all(body: PublishAllIn):
    global _BATCH_PUBLISH_STATE, _BATCH_TASK

    if _BATCH_TASK is not None and not _BATCH_TASK.done():
        raise HTTPException(409, "当前已有全平台一键发布任务正在执行，请等待完成")

    title_clean = body.title.strip()
    desc_clean = body.desc.strip()
    _validate_publish_copy(title_clean, desc_clean)

    media_paths: list[str] = []
    if body.media_path.strip():
        resolved_media = _validate_media_path(body.media_path)
        media_paths = [str(resolved_media)]
        inferred_type = "video" if resolved_media.suffix.lower() in VIDEO_EXTS else "images"
    else:
        inferred_type = "video" if body.media_type == "video" else "images"

    order = [str(x).strip().lower() for x in (body.platforms or []) if str(x).strip()]
    if not order:
        order = [p["key"] for p in PLATFORMS]

    with get_session() as s:
        accounts = list(s.exec(select(DouyinAccount)).all())

    targets: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for plat in order:
        meta = _PLATFORM_MAP.get(plat)
        if not meta:
            continue
        acc = _pick_active_account(accounts, plat)
        if acc is None:
            skipped.append({"platform": plat, "label": meta["label"], "reason": "未登录"})
            continue
        targets.append(
            {
                "platform": plat,
                "label": meta["label"],
                "account_id": acc.id,
                "nickname": acc.nickname or f"账号#{acc.id}",
                "status": "pending",
                "task_id": None,
                "live_stage": "",
                "result_url": "",
                "error": "",
            }
        )

    if not targets:
        raise HTTPException(400, "当前没有已登录的可发布平台账号，请先点击对应平台扫码登录")

    batch_id = uuid.uuid4().hex[:12]
    _BATCH_PUBLISH_STATE = {
        "batch_id": batch_id,
        "running": True,
        "total": len(targets),
        "completed": 0,
        "succeeded": 0,
        "failed": 0,
        "current_platform": "",
        "current_label": "",
        "items": targets,
        "skipped": skipped,
    }
    _BATCH_TASK = asyncio.create_task(
        _run_publish_all_batch(
            batch_id,
            targets,
            media_paths=media_paths,
            media_type=inferred_type,
            title=title_clean,
            desc=desc_clean,
            topics=body.topics.strip(),
        )
    )
    return {"ok": True, "batch": _BATCH_PUBLISH_STATE}


@router.get("/api/studio/publish-all/status")
async def studio_publish_all_status():
    return {"batch": _BATCH_PUBLISH_STATE}
