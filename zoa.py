"""
ZOA (Zotero-Obsidian-AI Summary) — v1.2.2

Copyright (c) 2026 Heeyoung Lee. All rights reserved.
Licensed under the Creative Commons Attribution-NonCommercial 4.0 International (CC BY-NC 4.0) License. See LICENSE file in the project root for details.
"""

from __future__ import annotations
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import threading, os, re, time, unicodedata, sys
import tempfile
import hashlib
import json
import errno
import zoa_usage
import sqlite3
import urllib.error
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

# ─────────────────────────────────────────────
# App directory & Resource Path — PyInstaller compatible
# ─────────────────────────────────────────────
_APP_DIR_CACHE: Optional[Path] = None  # cached once per session to avoid path switching

def get_app_dir() -> Path:
    """Return the folder that contains the configuration.
    Result is cached for the lifetime of the process.
    If a local .env file exists in the executable/script directory, prioritize local directory.
    Otherwise, on macOS fall back to user's home directory (~/.zoa) to avoid read-only bundle errors.
    """
    global _APP_DIR_CACHE
    if _APP_DIR_CACHE is not None:
        return _APP_DIR_CACHE

    if getattr(sys, 'frozen', False):
        local_path = Path(sys.executable).resolve().parent
    else:
        local_path = Path(__file__).resolve().parent

    # Prioritize local directory if .env exists
    if (local_path / '.env').exists():
        _APP_DIR_CACHE = local_path
        return _APP_DIR_CACHE

    # On macOS fallback to home directory (~/.zoa)
    if sys.platform == 'darwin':
        path = Path.home() / '.zoa'
        path.mkdir(parents=True, exist_ok=True)
        _APP_DIR_CACHE = path
        return _APP_DIR_CACHE

    _APP_DIR_CACHE = local_path
    return _APP_DIR_CACHE

def get_resource_path(relative_path: str) -> Path:
    """Return the absolute path to a resource, compatible with PyInstaller's --onefile mode."""
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return Path(sys._MEIPASS) / relative_path
    return Path(__file__).parent / relative_path

def apply_window_icon(window):
    """Apply the high-resolution app icon to a window (Tk or Toplevel)."""
    try:
        icon_path = get_resource_path("app_icon.ico")
        if icon_path.exists():
            try:
                from PIL import Image, ImageTk
                with Image.open(icon_path) as img:
                    photo = ImageTk.PhotoImage(img)
                window.iconphoto(True, photo)
                window._icon_image = photo
            except Exception:
                window.iconbitmap(default=str(icon_path))
    except Exception:
        pass


# ─────────────────────────────────────────────
# Config / .env
# ─────────────────────────────────────────────
DEFAULT_MODEL = "gemini-4-hydrogen"


def load_config():
    config = {
        'GEMINI_KEY': '',
        'CLAUDE_KEY': '',
        'OPENAI_KEY': '',
        'DEEPSEEK_KEY': '',
        'API_PROVIDER': 'gemini',
        'PDF_PATH': '',
        'OBS_PATH': '',
        'ZOTERO_DB': '',
        'MODEL_NAME': DEFAULT_MODEL,
        'FILENAME_FMT': 'default',
        'PDF_MAX_PAGES': '30',
        'SKIP_EMPTY_ABS': 'False',
        'FULL_PDF': 'True',
        'USE_WIKILINKS': 'True',
        'USE_RECENT': 'False',
        'RECENT_DAYS': '7',
        'DUP_MODE': 'skip',
        'LIMIT': '500',
        'KEYWORD_COUNT': '5',
        'CUSTOM_PROMPT': 'False',
        'ADD_ZOTERO_NOTE': 'False',
        'ZOTERO_API_KEY': '',
        'ZOTERO_USER_ID': ''
    }
    env_path = get_app_dir() / '.env'
    model_present = False
    if env_path.exists():
        with open(env_path, encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('#'): continue
                if '=' in line:
                    k, v = line.split('=', 1)
                    k = k.strip(); v = v.strip().strip('"').strip("'")
                    if k == 'MODEL_NAME':
                        model_present = True
                    if k in config: config[k] = v
    if not model_present and config['API_PROVIDER'] != 'gemini':
        config['MODEL_NAME'] = ''
    return config

def atomic_write(path, data, *, expected=None, protect=False):
    """Stage writes beside the destination and keep the prior note for recovery."""
    path = Path(path)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        staged = Path(f.name)
    try:
        staged.write_bytes(data)
        if protect:
            if path.is_symlink():
                raise FileExistsError("Refusing to replace a symlink")
            current = path.read_bytes() if path.exists() else None
            if current != expected:
                raise FileExistsError("Note changed during analysis. Review and run again.")
            if current is not None:
                backup = path.parent / ".zoa-backups"
                backup.mkdir(exist_ok=True)
                stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
                marker = hashlib.sha256(path.name.encode()).hexdigest()[:10]
                with (backup / f"{stamp}-{path.stem[:60]}-{marker}.bak").open("xb") as f:
                    f.write(current)
                if path.is_symlink() or path.read_bytes() != current:
                    raise FileExistsError("Note changed while backing up.")
            else:
                # Exclusive creation also protects a note created after the check.
                if os.name == "nt":
                    # Windows rename fails if the destination was created concurrently.
                    staged.rename(path)
                else:
                    try:
                        os.link(staged, path)
                    except OSError as exc:
                        if exc.errno not in (errno.EPERM, errno.ENOTSUP, errno.EXDEV):
                            raise
                        with path.open("xb") as destination:
                            destination.write(data)
                return
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def note_destination(folder, filename, link, key):
    """Use a stable suffix for unrelated files with the same human-readable name."""
    available = None
    for name in (filename, f"{Path(filename).stem} [{key}].md"):
        path = Path(folder) / name
        if path.is_symlink():
            continue
        if not path.exists():
            available = available or path
            continue
        data = path.read_bytes()
        header = data.decode("utf-8-sig", errors="replace").splitlines()
        if header and header[0] == "---" and "---" in header[1:]:
            values = [line.split(":", 1)[1].strip() for line in header[1:header.index("---", 1)]
                      if line.startswith("zotero_link:")]
            if len(values) == 1 and values[0] in (link, f'"{link}"', f"'{link}'"):
                return path, data
    if available is not None:
        return available, None
    raise FileExistsError("Both candidate filenames are owned by other notes.")


def save_config(cfg: dict) -> bool:
    """Write the given config dict to .env next to the exe/script."""
    try:
        env_path = get_app_dir() / '.env'
        lines = [
            "# ZOA (Zotero-Obsidian-AI Summary) — Configuration (auto-generated)",
            "# Do NOT share this file or commit it to version control.\n",
            f"GEMINI_KEY={cfg.get('GEMINI_KEY', '')}",
            f"CLAUDE_KEY={cfg.get('CLAUDE_KEY', '')}",
            f"OPENAI_KEY={cfg.get('OPENAI_KEY', '')}",
            f"DEEPSEEK_KEY={cfg.get('DEEPSEEK_KEY', '')}",
            f"API_PROVIDER={cfg.get('API_PROVIDER', 'gemini')}",
            f"PDF_PATH={cfg.get('PDF_PATH', '')}",
            f"OBS_PATH={cfg.get('OBS_PATH', '')}",
            f"ZOTERO_DB={cfg.get('ZOTERO_DB', '')}",
            f"MODEL_NAME={cfg.get('MODEL_NAME', DEFAULT_MODEL)}",
            f"FILENAME_FMT={cfg.get('FILENAME_FMT', 'default')}",
            f"PDF_MAX_PAGES={cfg.get('PDF_MAX_PAGES', '30')}",
            f"SKIP_EMPTY_ABS={cfg.get('SKIP_EMPTY_ABS', 'False')}",
            f"FULL_PDF={cfg.get('FULL_PDF', 'True')}",
            f"USE_WIKILINKS={cfg.get('USE_WIKILINKS', 'True')}",
            f"USE_RECENT={cfg.get('USE_RECENT', 'False')}",
            f"RECENT_DAYS={cfg.get('RECENT_DAYS', '7')}",
            f"DUP_MODE={cfg.get('DUP_MODE', 'skip')}",
            f"LIMIT={cfg.get('LIMIT', '500')}",
            f"KEYWORD_COUNT={cfg.get('KEYWORD_COUNT', '5')}",
            f"CUSTOM_PROMPT={cfg.get('CUSTOM_PROMPT', 'False')}",
            f"ADD_ZOTERO_NOTE={cfg.get('ADD_ZOTERO_NOTE', 'False')}",
            f"ZOTERO_API_KEY={cfg.get('ZOTERO_API_KEY', '')}",
            f"ZOTERO_USER_ID={cfg.get('ZOTERO_USER_ID', '')}",
        ]
        if any('\n' in str(v) or '\r' in str(v) for v in cfg.values()):
            raise ValueError("Settings cannot contain line breaks.")
        atomic_write(env_path, ('\n'.join(lines) + '\n').encode('utf-8'))
        return True
    except Exception as e:
        if threading.current_thread() is threading.main_thread():
            messagebox.showerror("Error", f"Failed to save configuration: {e}")
        else:
            print(f"[ZOA] Failed to save configuration: {e}", file=sys.stderr)
        return False

def config_is_complete(cfg: dict) -> bool:
    """Return True only if at least one API key is present."""
    return bool(
        cfg.get('GEMINI_KEY', '').strip() or
        cfg.get('CLAUDE_KEY', '').strip() or
        cfg.get('OPENAI_KEY', '').strip() or
        cfg.get('DEEPSEEK_KEY', '').strip()
    )

CONFIG          = load_config()
GEMINI_KEY      = CONFIG.get('GEMINI_KEY', '')
CLAUDE_KEY      = CONFIG.get('CLAUDE_KEY', '')
OPENAI_KEY      = CONFIG.get('OPENAI_KEY', '')
DEEPSEEK_KEY    = CONFIG.get('DEEPSEEK_KEY', '')
API_PROVIDER    = CONFIG.get('API_PROVIDER', 'gemini')
PDF_PATH        = CONFIG.get('PDF_PATH', '')
OBS_PATH        = CONFIG.get('OBS_PATH', '')
ZOTERO_DB       = CONFIG.get('ZOTERO_DB', '')
MODEL_NAME      = CONFIG.get('MODEL_NAME', DEFAULT_MODEL)
ADD_ZOTERO_NOTE = CONFIG.get('ADD_ZOTERO_NOTE', 'False')
ZOTERO_API_KEY  = CONFIG.get('ZOTERO_API_KEY', '')
ZOTERO_USER_ID  = CONFIG.get('ZOTERO_USER_ID', '')

# Check Available Model here:
# Gemini   - https://ai.google.dev/gemini-api/docs/models
# Claude   - https://platform.claude.com/docs/en/about-claude/models/overview
# OpenAI   - https://developers.openai.com/api/docs/models
# DeepSeek - https://api-docs.deepseek.com/quick_start/pricing

PROVIDER_MODELS = {
    "Google Gemini": [
        "gemini-4-carbon",
        "gemini-4-neon",
        "gemini-helium",
        "gemini-4-hydrogen",
        "gemini-3.8-flash",
        "gemini-3.6-flash",
        "gemini-3.5-flash-lite",
        "gemini-3.1-flash-lite",
    ],
    "Anthropic Claude": [
        "claude-fable-5-2",
        "claude-opus-5-5",
        "claude-sonnet-5-5",
        "claude-haiku-5-5",
        "claude-fable-5-1",
        "claude-opus-5",
        "claude-sonnet-5",
        "claude-opus-4-8",
        "claude-opus-4-7",
        "claude-opus-4-6",
        "claude-sonnet-4-6",
        "claude-haiku-4-5-20251001",
    ],
    "OpenAI": [
        "gpt-6.3-astra",
        "gpt-6.2-astra",
        "gpt-6.2-sol",
        "gpt-6.1-sol",
        "gpt-6.1-terra",
        "gpt-6-luna",
        "gpt-6-astra",
        "gpt-6-sol",
        "gpt-5.6-sol",
        "gpt-5.6-terra",
        "gpt-5.6-luna",
    ],
    "DeepSeek": [
        "deepseek-v4-pro",
        "deepseek-flash",
    ],
}

PROVIDER_DEFAULT_MODELS = {
    "Google Gemini": "gemini-4-hydrogen",
    "Anthropic Claude": "claude-sonnet-5-5",
    "OpenAI": "gpt-6.2-sol",
    "DeepSeek": "deepseek-flash",
}

DEPRECATED_MODEL_MIGRATION = {
    "gemini-2.5-pro": "gemini-4-carbon",
    "gemini-4-argon": "gemini-4-carbon",
    "gemini-2.5-flash": "gemini-3.5-flash-lite",
    "gemini-2.5-flash-lite": "gemini-3.5-flash-lite",
    "gemini-3.7-flash": "gemini-3.8-flash",
    "gemini-3.5-flash": "gemini-4-hydrogen",
    "gemini-3.1-flash-image": "gemini-4-hydrogen",
    "gemini-3-pro-image": "gemini-4-hydrogen",
    "gemini-3.1-flash-live-preview": "gemini-4-hydrogen",
    "claude-fable-5": "claude-fable-5-2",
    "deepseek-v4-flash": "deepseek-flash",
}


def resolve_model_name(model_name: str, provider_name=None) -> tuple[str, Optional[str]]:
    """Map deprecated or non-text model IDs to their active replacement."""
    cleaned = (model_name or "").strip()
    if not cleaned:
        fallback = PROVIDER_DEFAULT_MODELS.get(provider_name, DEFAULT_MODEL)
        return fallback, f"Empty model name. Using default '{fallback}'."
    replacement = DEPRECATED_MODEL_MIGRATION.get(cleaned)
    if replacement:
        return replacement, f"Deprecated model '{cleaned}' automatically mapped to '{replacement}'."
    return cleaned, None


PROVIDER_KEYS = {
    "Google Gemini": "GEMINI_KEY",
    "Anthropic Claude": "CLAUDE_KEY",
    "OpenAI": "OPENAI_KEY",
    "DeepSeek": "DEEPSEEK_KEY"
}

# ─────────────────────────────────────────────
# Package check
# ─────────────────────────────────────────────
PROVIDER_NAMES = {
    "gemini": "Google Gemini", "claude": "Anthropic Claude",
    "openai": "OpenAI", "deepseek": "DeepSeek",
}


def provider_credentials(cfg):
    """Bind endpoint and credential to the same immutable run selection."""
    code = cfg.get("API_PROVIDER", "gemini")
    if code not in PROVIDER_NAMES:
        raise ValueError("Unknown API provider. Check Settings.")
    name = PROVIDER_NAMES[code]
    return code, name, cfg.get(PROVIDER_KEYS[name], "").strip()


def check_and_import():
    missing = []
    # Core requirement for PDF extraction
    for pkg, imp in [("pypdf", "pypdf")]:
        try: __import__(imp)
        except ImportError: missing.append(pkg)
    return missing

# ─────────────────────────────────────────────
# REST API Client Helpers (Pure Python)
# ─────────────────────────────────────────────
def _format_http_error(e) -> str:
    """Decode and format an urllib HTTPError into a concise diagnostic string."""
    try:
        body = e.read().decode("utf-8", errors="replace").strip()
    except Exception:
        body = str(e)
    return f"HTTP {e.code}: {body[:300]}"


class ModelRequestError(RuntimeError):
    def __init__(self, error):
        self.code = error.code
        self.retryable = error.code in (408, 429, 500, 502, 503, 504)
        super().__init__(f"HTTP {error.code} ({error.reason})")


def call_gemini_api(api_key: str, model: str, prompt: str, *, usage=None) -> str:
    """Call Google Gemini Interactions API v1 via pure-Python standard library REST."""
    import urllib.request
    import urllib.error
    import json

    url = "https://generativelanguage.googleapis.com/v1/interactions"
    headers = {
        "x-goog-api-key": (api_key or "").strip(),
        "Content-Type": "application/json",
    }
    data = {
        "model": model,
        "input": prompt,
        "store": False,
        "generation_config": {"max_output_tokens": zoa_usage.OUTPUT_LIMIT},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            res_data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise ModelRequestError(e) from e
    if usage is not None:
        usage["usage"] = res_data.get("usage") or res_data.get("usageMetadata") or {}

    if res_data.get("errors") or res_data.get("status", "completed") != "completed":
        raise RuntimeError("Gemini reported an API error.")

    steps = res_data.get("steps") or []
    trailing_outputs = []
    for step in reversed(steps):
        if isinstance(step, dict) and step.get("type") == "model_output":
            trailing_outputs.append(step)
        elif trailing_outputs:
            break
    trailing_outputs.reverse()

    def _extract_step_texts(step_list):
        collected = []
        for step in step_list:
            if not isinstance(step, dict) or step.get("type") != "model_output":
                continue
            for part in step.get("content") or []:
                if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                    collected.append(part["text"])
        return collected

    texts = _extract_step_texts(trailing_outputs)
    if not texts and steps:
        texts = _extract_step_texts(steps)

    if not texts:
        for item in res_data.get("outputs") or []:
            if isinstance(item, dict) and item.get("text"):
                if item.get("type", "text") == "text":
                    texts.append(item["text"])

    joined = "\n".join(texts).strip()
    if joined:
        return joined
    raise ValueError("No usable text in Gemini response")


def call_claude_api(api_key, model, prompt, *, usage=None):
    import urllib.request
    import urllib.error
    import json

    url = "https://api.anthropic.com/v1/messages"
    headers = {
        "x-api-key": (api_key or "").strip(),
        "anthropic-version": "2023-06-01",
        "content-type": "application/json"
    }
    data = {
        "model": model,
        "max_tokens": zoa_usage.OUTPUT_LIMIT,
        "messages": [
            {"role": "user", "content": prompt}
        ]
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers=headers,
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            res_data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise ModelRequestError(e) from e
    if usage is not None:
        usage["usage"] = res_data.get("usage") or res_data.get("usageMetadata") or {}

    if res_data.get("stop_reason") == "max_tokens":
        raise ValueError("Incomplete Claude output")
    blocks = [
        b["text"]
        for b in res_data.get("content", [])
        if isinstance(b, dict) and b.get("type") == "text" and b.get("text")
    ]
    if blocks and any(b.strip() for b in blocks):
        return "\n".join(blocks).strip()
    raise ValueError("No usable text in API response")


def call_openai_compatible_api(url, api_key, model, prompt, *, usage=None):
    import urllib.request
    import urllib.error
    import json

    headers = {
        "Authorization": f"Bearer {(api_key or '').strip()}",
        "Content-Type": "application/json"
    }
    data = {
        "model": model,
        "messages": [
            {"role": "user", "content": prompt}
        ]
    }
    limit_key = "max_tokens" if url.startswith("https://api.deepseek.com/") else "max_completion_tokens"
    data[limit_key] = zoa_usage.OUTPUT_LIMIT
    req = urllib.request.Request(
        url,
        data=json.dumps(data).encode("utf-8"),
        headers=headers,
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as response:
            res_data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise ModelRequestError(e) from e
    if usage is not None:
        usage["usage"] = res_data.get("usage") or res_data.get("usageMetadata") or {}

    choices = res_data.get("choices") or []
    if choices and isinstance(choices[0], dict):
        if choices[0].get("finish_reason") in ("length","content_filter"):
            raise ValueError("Incomplete model output")
        content = choices[0].get("message", {}).get("content")
        if isinstance(content, str) and content.strip():
            return content.strip()
    raise ValueError("No usable text in API response")

# ─────────────────────────────────────────────
# Zotero Web API Client Helpers & Formatters
# ─────────────────────────────────────────────
_CACHED_ZOTERO_USER_IDS: dict[str, str] = {}


def get_zotero_user_id(api_key: str) -> Optional[str]:
    """Fetch the numeric userID associated with the Zotero API key."""
    cleaned_key = (api_key or "").strip()
    if not cleaned_key:
        return None
    if cleaned_key in _CACHED_ZOTERO_USER_IDS:
        return _CACHED_ZOTERO_USER_IDS[cleaned_key]

    import urllib.request
    import json
    url = "https://api.zotero.org/keys/current"
    req = urllib.request.Request(
        url,
        headers={
            "Zotero-API-Key": cleaned_key,
            "Zotero-API-Version": "3"
        }
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            uid = str(data.get("userID", "")).strip()
            if uid:
                _CACHED_ZOTERO_USER_IDS[cleaned_key] = uid
                return uid
    except Exception:
        pass
    return None

def call_zotero_add_note(api_key: str, user_id: str, parent_item_key: str, note_html: str, tags: list = None) -> tuple[bool, str]:
    """Create a child note under the specified parent item via Zotero Web API."""
    import urllib.request
    import urllib.error
    import json

    api_key = (api_key or '').strip()
    user_id = (user_id or '').strip()
    if not api_key:
        return False, "Missing Zotero API Key"

    if not user_id:
        user_id = get_zotero_user_id(api_key) or ''
        if not user_id:
            return False, "Could not determine Zotero User ID (check API key permissions)"

    # The lookup helper caches by API key. Do not persist credentials from a
    # running job over newer settings that may belong to a different account.
    if not re.fullmatch(r"[0-9]+", user_id) or not re.fullmatch(r"[A-Za-z0-9]+", parent_item_key):
        return False, "Invalid Zotero user or item ID"
    url = f"https://api.zotero.org/users/{user_id}/items"
    headers = {
        "Zotero-API-Key": api_key,
        "Zotero-API-Version": "3",
        "Content-Type": "application/json"
    }
    note_item = {
        "itemType": "note",
        "parentItem": parent_item_key,
        "note": note_html,
        "tags": [{"tag": t} for t in (tags or ["ai-summary"])]
    }
    # Read before writing. If ownership or pagination is uncertain, avoid a duplicate.
    lookup = urllib.request.Request(
        f"{url}/{parent_item_key}/children?itemType=note&limit=100", headers=headers
    )
    try:
        with urllib.request.urlopen(lookup, timeout=15) as response:
            children = json.loads(response.read())
            if not isinstance(children, list):
                return False, "Could not verify existing notes"
            for child in children:
                data = child["data"]
                if (re.search(r"<h2[^>]*>AI Summary \(", data.get("note", ""))
                        and any(t.get("tag") == "ai-summary" for t in data.get("tags", []))):
                    return True, "Existing AI summary kept. Zotero was not updated."
            if "Total-Results" not in response.headers and len(children)>=100:
                return False, "Could not verify pagination"
            if int(response.headers.get("Total-Results", len(children))) > len(children):
                return False, "Too many child notes to safely verify"
            if int(response.headers.get("Backoff", 0)) > 0:
                return False, "Zotero requested backoff. Retry after the server delay."
    except urllib.error.HTTPError as exc:
        return False, f"Zotero lookup HTTP {exc.code}"
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        return False, f"Could not verify existing notes ({type(exc).__name__})"
    payload = json.dumps([note_item]).encode("utf-8")
    headers["Zotero-Write-Token"] = hashlib.sha256(payload).hexdigest()[:32]
    req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode('utf-8'))
            if isinstance(data, dict):
                if data.get("failed"):
                    first_err = next(iter(data["failed"].values()), {})
                    return False, first_err.get("message", "API write failed")
                if data.get("successful", {}).get("0", {}).get("key"):
                    return True, "Success"
            return False, "Zotero did not confirm creation"
    except urllib.error.HTTPError as e:
        try:
            err_body = e.read().decode('utf-8')
        except Exception:
            err_body = str(e)
        return False, f"HTTP {e.code}: {err_body[:100]}"
    except Exception as e:
        return False, str(e)

def markdown_to_zotero_html(summary_text: str) -> str:
    """Convert markdown summary into clean HTML suitable for Zotero notes."""
    import html

    def _format_inline_html(raw_text: str) -> str:
        escaped = html.escape(raw_text)
        escaped = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', escaped)
        escaped = re.sub(r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', r'<em>\1</em>', escaped)
        escaped = re.sub(r'`([^`]+?)`', r'<code>\1</code>', escaped)
        return escaped

    lines = summary_text.strip().splitlines()
    html_lines = []
    in_list = False

    for line in lines:
        raw_line = line.strip()
        if not raw_line:
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            continue

        if raw_line.startswith("### "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            title = _format_inline_html(raw_line[4:])
            html_lines.append(f"<h3>{title}</h3>")
        elif raw_line.startswith("## "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            title = _format_inline_html(raw_line[3:])
            html_lines.append(f"<h2>{title}</h2>")
        elif raw_line.startswith("# "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            title = _format_inline_html(raw_line[2:])
            html_lines.append(f"<h1>{title}</h1>")
        elif raw_line.startswith("- ") or raw_line.startswith("* "):
            if not in_list:
                html_lines.append("<ul>")
                in_list = True
            content = _format_inline_html(raw_line[2:])
            html_lines.append(f"<li>{content}</li>")
        else:
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            content = _format_inline_html(raw_line)
            html_lines.append(f"<p>{content}</p>")

    if in_list:
        html_lines.append("</ul>")

    return "\n".join(html_lines)

# ─────────────────────────────────────────────
# Utilities
# ─────────────────────────────────────────────
def clean_filename(text, max_stem_len=180):
    if not text:
        return "No_Title"
    text = unicodedata.normalize('NFC', text)
    text = re.sub(r'[\r\n\t]+', ' ', text)
    text = re.sub(r'[\\/*?:"<>|\x00-\x1f]', '', text)
    text = re.sub(r'\s+', ' ', text).strip()

    has_md = text.lower().endswith('.md')
    stem = text[:-3] if has_md else text
    stem = stem.strip('. ')
    if re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?", stem):
        stem = "_" + stem
    if max_stem_len and len(stem) > max_stem_len:
        stem = stem[:max_stem_len].rstrip('. ').strip()
    if not stem:
        stem = "No_Title"
    return f"{stem}.md" if has_md else stem

def normalize_str(text):
    if not text: return ""
    return unicodedata.normalize('NFC', text)

def sanitize_yaml(text):
    if not text: return ""
    text = unicodedata.normalize('NFC', text)
    return json.dumps(" ".join(text.split()), ensure_ascii=False)[1:-1]


def sanitize_abstract(text):
    if not text: return "(No abstract available)"
    text = unicodedata.normalize('NFC', text)
    lines = text.replace('\r\n', '\n').replace('\r', '\n').split('\n')
    result = []
    for line in lines:
        stripped = line.strip()
        if stripped:
            result.append(f"> {stripped}")
        else:
            result.append(">")
    return '\n'.join(result)

def clean_date(raw_date: str) -> str:
    if not raw_date: return "No Date"
    raw_date = raw_date.strip()
    
    # 1. Check YYYY-MM-DD
    m3 = re.search(r'(\d{4})[-/](\d{2})[-/](\d{2})', raw_date)
    if m3:
        year, month, day = m3.groups()
        if day == '00' or day == '0':
            return f"{year}-{month}"
        return f"{year}-{month}-{day}"
        
    # 2. Check YYYY-MM
    m2 = re.search(r'(\d{4})[-/](\d{2})', raw_date)
    if m2:
        year, month = m2.groups()
        return f"{year}-{month}"
        
    # 3. Check YYYY
    m1 = re.search(r'\d{4}', raw_date)
    if m1:
        return m1.group(0)
        
    return raw_date

# ── SQLite helpers ──────────────────────────
def get_zotero_db(db_path=None):
    import sqlite3
    db_path = db_path or ZOTERO_DB or str(Path.home() / 'Zotero' / 'zotero.sqlite')
    if not os.path.exists(db_path):
        raise FileNotFoundError(f"zotero.sqlite not found: {db_path}")
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)

def sqlite_get_collections(db):
    cur = db.execute(
        """SELECT c.collectionID, c.key, c.collectionName, c.parentCollectionID, g.groupID, c.libraryID
           FROM collections c JOIN libraries l ON c.libraryID=l.libraryID
           LEFT JOIN groups g ON g.libraryID=c.libraryID
           WHERE l.type IN ('user','group') AND c.collectionID NOT IN
           (SELECT collectionID FROM deletedCollections)"""
    )
    return [{'id': r[0], 'key': r[1], 'name': r[2], 'parent': r[3], 'group': r[4], 'library_id': r[5]} for r in cur.fetchall()]

def sqlite_get_collection_tree_ids(db, root_id: int) -> list[int]:
    """Return root_id and all descendant collectionIDs with cycle protection."""
    cols = sqlite_get_collections(db)
    children_map: dict[Optional[int], list[int]] = {}
    for c in cols:
        children_map.setdefault(c['parent'], []).append(c['id'])

    ids: list[int] = []
    visited: set[int] = set()

    def _collect(cid: int):
        if cid in visited:
            return
        visited.add(cid)
        ids.append(cid)
        for child_id in children_map.get(cid, []):
            _collect(child_id)

    if any(c['id'] == root_id for c in cols):
        _collect(root_id)
    return ids

def sqlite_get_collection_ids(db, root_name):
    cols = sqlite_get_collections(db)
    roots = [c for c in cols if c['name'] == root_name]
    if not roots:
        return []
    ids: list[int] = []
    visited: set[int] = set()

    def find(pid):
        for c in cols:
            if c['parent'] == pid and c['id'] not in visited:
                visited.add(c['id'])
                ids.append(c['id'])
                find(c['id'])

    for root in roots:
        if root['id'] not in visited:
            visited.add(root['id'])
            ids.append(root['id'])
            find(root['id'])
    return ids

def sqlite_get_collection_entries(db) -> list[dict]:
    """Return collections with IDs and disambiguated display labels for duplicate names."""
    cols = sqlite_get_collections(db)
    by_id = {c['id']: c for c in cols}
    name_counts: dict[str, int] = {}
    for c in cols:
        name_counts[c['name']] = name_counts.get(c['name'], 0) + 1

    entries = []
    for c in cols:
        if name_counts.get(c['name'], 0) > 1:
            parts = [c['name']]
            cur_parent = c['parent']
            visited = {c['id']}
            while cur_parent is not None and cur_parent in by_id and cur_parent not in visited:
                visited.add(cur_parent)
                parent_col = by_id[cur_parent]
                parts.append(parent_col['name'])
                cur_parent = parent_col['parent']
            display = " / ".join(reversed(parts))
        else:
            display = c['name']
        if c.get('group'):
            display = f"Group {c['group']} / {display}"
        entries.append({**c, 'display': display})

    entries.sort(key=lambda e: e['display'].lower())
    return entries

def sqlite_get_navigation(db):
    """Keep library IDs separate from collection IDs, including empty libraries."""
    group_name = "g.name" if any(r[1] == "name" for r in db.execute("PRAGMA table_info(groups)")) else "NULL"
    rows = db.execute(f"""
        SELECT l.libraryID, l.type, g.groupID, {group_name}
        FROM libraries l LEFT JOIN groups g ON l.libraryID=g.libraryID
        WHERE l.type IN ('user','group')
        ORDER BY l.type='user' DESC, 4 COLLATE NOCASE, l.libraryID
    """)
    libraries = [
        {"library_id": lid, "kind": "library",
         "name": "My Library" if kind == "user" else name or f"Group {gid or lid}"}
        for lid, kind, gid, name in rows
    ]
    return libraries + sqlite_get_collection_entries(db)


def sqlite_get_items(db, col_ids=None, limit=500, library_ids=None):
    """Union selected libraries and collections before applying the global limit."""
    base_types = "('journalArticle','conferencePaper','preprint','report','thesis')"
    conditions, params = [], []
    if library_ids:
        placeholders = ",".join("?" * len(library_ids))
        conditions.append(f"i.libraryID IN ({placeholders})")
        params.extend(library_ids)
    if col_ids:
        placeholders = ",".join("?" * len(col_ids))
        conditions.append(f"i.itemID IN (SELECT itemID FROM collectionItems WHERE collectionID IN ({placeholders}))")
        params.extend(col_ids)
    if not conditions and (col_ids is not None or library_ids is not None):
        return []  # A vanished selection must never broaden to all libraries.
    scope = " OR ".join(conditions) or "1"
    for date_col in ("i.dateModified", "i.dateAdded"):
        try:
            query = f"""
                SELECT i.itemID, i.key, i.dateAdded, {date_col}
                FROM items i
                JOIN itemTypes it ON i.itemTypeID = it.itemTypeID
                WHERE ({scope})
                  AND it.typeName IN {base_types}
                  AND i.itemID NOT IN (SELECT itemID FROM deletedItems)
                  AND i.libraryID IN (SELECT libraryID FROM libraries WHERE type IN ('user','group'))
                ORDER BY i.dateAdded DESC
                LIMIT ?
            """
            rows = db.execute(query, [*params, limit]).fetchall()
            return [
                {'itemID': r[0], 'key': r[1], 'dateAdded': r[2], 'dateModified': r[3]}
                for r in rows
            ]
        except Exception:
            if date_col == "i.dateAdded":
                raise
    return []

def available_pdf(path):
    path = Path(path).absolute()
    if str(path).startswith(("\\\\", "//")) or path.suffix.lower() != ".pdf":
        return False
    if path.is_symlink() or path.resolve() != path or not path.is_file():
        return False
    stat = path.stat()
    return (0 < stat.st_size <= 80_000_000
            and not getattr(stat, "st_file_attributes", 0) & 0x441000
            and not getattr(stat, "st_flags", 0) & 0x40000000)


def sqlite_get_attachment_pdf(db, item_id: int, pdf_root_path: str = "", db_path=None) -> Optional[str]:
    """Resolve an attached PDF file path directly from Zotero's itemAttachments table."""
    try:
        rows = db.execute("""
            SELECT i.key, ia.path, ia.contentType
            FROM itemAttachments ia
            JOIN items i ON ia.itemID = i.itemID
            WHERE ia.parentItemID = ? AND ia.linkMode IN (0,1,2)
              AND ia.itemID NOT IN (SELECT itemID FROM deletedItems)
              AND (ia.contentType = 'application/pdf' OR LOWER(COALESCE(ia.path, '')) LIKE '%.pdf')
            ORDER BY ia.itemID
        """, [item_id]).fetchall()

        db_storage = Path(db_path or ZOTERO_DB or str(Path.home() / 'Zotero' / 'zotero.sqlite')).parent / 'storage'
        if len(rows) > 1:
            return None
        for att_key, att_path, _ in rows:
            if not att_path or not att_path.lower().endswith(".pdf"):
                continue
            if att_path.startswith("storage:"):
                rel_file = att_path[len("storage:"):].lstrip("/\\")
                if (not rel_file or Path(rel_file).name != rel_file
                        or not re.fullmatch(r"[A-Za-z0-9]+", att_key)):
                    continue
                candidates = [str(db_storage / att_key / rel_file)]
                if pdf_root_path:
                    candidates.append(os.path.join(pdf_root_path, att_key, rel_file))
                for cand in candidates:
                    if available_pdf(cand):
                        return cand
            elif att_path.startswith("attachments:") and pdf_root_path:
                base = Path(pdf_root_path).resolve()
                candidate = (base / att_path[len("attachments:"):].lstrip("/\\")).absolute()
                if base in candidate.parents and available_pdf(candidate):
                    return str(candidate)
            elif os.path.isabs(att_path) and available_pdf(att_path):
                return att_path
    except Exception:
        return None
    return None

def sqlite_get_item_data(db, item_id):
    cur = db.execute("""
        SELECT f.fieldName, iv.value
        FROM itemData id_
        JOIN itemDataValues iv ON id_.valueID = iv.valueID
        JOIN fields f ON id_.fieldID = f.fieldID
        WHERE id_.itemID = ?
    """, [item_id])
    return {r[0]: r[1] for r in cur.fetchall()}

def sqlite_get_creators(db, item_id):
    cur = db.execute("""
        SELECT c.lastName, c.firstName, ct.creatorType
        FROM itemCreators ic
        JOIN creators c ON ic.creatorID = c.creatorID
        JOIN creatorTypes ct ON ic.creatorTypeID = ct.creatorTypeID
        WHERE ic.itemID = ?
        ORDER BY ic.orderIndex
    """, [item_id])
    return [{'lastName': r[0] or '', 'firstName': r[1] or '', 'type': r[2]} for r in cur.fetchall()]

def sqlite_get_tags(db, item_id):
    cur = db.execute("""
        SELECT t.name FROM itemTags it
        JOIN tags t ON it.tagID = t.tagID
        WHERE it.itemID = ?
    """, [item_id])
    return [r[0] for r in cur.fetchall()]

def sqlite_get_collection_names(db):
    cur = db.execute("SELECT collectionName FROM collections ORDER BY collectionName")
    return [r[0] for r in cur.fetchall()]

def index_pdf_files(root_path):
    out = []
    for root, _, files in os.walk(root_path):
        for f in files:
            if f.lower().endswith('.pdf'):
                out.append({'name': f, 'path': os.path.join(root, f),
                            'clean_name': normalize_str(f).lower()})
    return out

def find_best_pdf_match(fields, creators_raw, pdf_index):
    try:
        if not creators_raw: return None
        author_last = creators_raw[0].get('lastName', '') or creators_raw[0].get('firstName', '')
        year_m = re.search(r'\d{4}', fields.get('date', ''))
        year = year_m.group(0) if year_m else None
        title = fields.get('title', '')
        if not author_last or not year or not title: return None
        ta = normalize_str(author_last).lower(); ty = str(year)
        # Only accept a unique, complete title. Author + year alone are ambiguous.
        def parts(value):
            return re.findall(r"[^\W_]+", normalize_str(value).casefold())
        words = parts(title)
        if len(words) < 3:
            return None
        matches = []
        for pdf in pdf_index:
            tokens = parts(Path(pdf["clean_name"]).stem)
            # An extra suffix may identify a reply, appendix or second version.
            if tokens[:len(parts(ta)) + 1 + len(words)] == parts(ta) + [ty] + words:
                matches.append((pdf["path"], tokens == parts(ta) + [ty] + words))
        return matches[0][0] if len(matches) == 1 and matches[0][1] else None
    except: return None

def to_wikilinks(items):
    return ", ".join(f"[[{i.strip()}]]" for i in items if i.strip())

def extract_keywords_from_summary(summary_text):
    section = re.split(r"(?im)^#{1,6}\s*(?:\d+[.)]\s*)?(?:keywords|키워드)\b", summary_text)
    if len(section) < 2:
        return []
    block = re.split(r"(?m)^#{1,6}\s+", section[-1])[0]
    matches = re.findall(r"(?<!\S)#([\w\-]+)", block)
    return list({word.casefold(): word for word in matches}.values())


def apply_wikilinks_to_summary(summary_text, keywords):
    terms = sorted((re.escape(k) for k in keywords if k), key=len, reverse=True)
    if not terms:
        return summary_text
    pattern = re.compile(
        r"\x60{3}[\s\S]*?\x60{3}|\x60[^\x60\n]*\x60|\[\[.*?\]\]|\[[^\]]*\]\([^)]*\)|https?://\S+"
        r"|(?<![\w#-])(?P<word>" + "|".join(terms) + r")(?![\w-])", re.I)
    seen = {}
    def link(match):
        word = match.group("word")
        if not word or seen.get(word.casefold(), 0) >= 2:
            return match[0]
        seen[word.casefold()] = seen.get(word.casefold(), 0) + 1
        return f"[[{word}]]"
    return pattern.sub(link, summary_text)


# ─────────────────────────────────────────────
# Design tokens — ZOA Academic Signature
# ─────────────────────────────────────────────
BG           = "#F5F6F7"       # warm off-white page
BG_CARD      = "#FFFFFF"
BG_INPUT     = "#FFFFFF"
BG_HOVER     = "#EDF0F3"
BG_SEL       = "#F8E9E7"       # Deep Violet Gray (selected row fill)
FG           = "#20272D"
FG_MID       = "#414D58"
FG_DIM       = "#626E78"
FG_LIGHT     = "#929BA3"
BORDER       = "#DDE1E4"
BORDER_MID   = "#B7BFC6"
ACCENT       = "#963B32"       # Deep Violet Gray (primary accent)
ACCENT_H     = "#7E2F28"       # Darker Deep Violet Gray (hover)
ACCENT_POINT = "#9E382C"       # Academic Crimson Red (run button)
ACCENT_POINT_H = "#812C23"     # Darker Academic Crimson Red (hover)
LOG_BG       = "#FAFBFC"
LOG_FG       = "#394754"
LOG_OK       = "#256150"       # Deep Violet for success logs
LOG_SKIP     = "#62717D"
LOG_WARN     = "#8B561D"
TAG_BG       = "#F6E6E2"       # Light violet gray for tag backgrounds
TAG_FG       = "#863427"       # Deep Violet for tag text

# Fonts — larger, readable
FONT_H1       = ("Segoe UI", 14, "bold")
FONT_APPNAME  = ("Segoe UI", 15, "bold")
FONT_SUBNAME = ("Segoe UI",      10)
FONT_VER      = ("Segoe UI", 9)
FONT_SEC     = ("Segoe UI",      10, "bold")   # section labels
FONT_LABEL    = ("Segoe UI", 10)
FONT_LABEL_B  = ("Segoe UI", 11, "bold")
FONT_SMALL    = ("Segoe UI", 10)
FONT_ENTRY    = ("Segoe UI", 10)
FONT_BTN_P    = ("Segoe UI", 10, "bold")
FONT_BTN_G    = ("Segoe UI", 10)
FONT_LOG      = ("Segoe UI", 10)
FONT_STATUS   = ("Segoe UI", 10)
FONT_TAG      = ("Segoe UI", 9)
FONT_MONO     = ("Consolas", 9)

# ─────────────────────────────────────────────
# Prompt Templates and Helpers
# ─────────────────────────────────────────────
DEFAULT_PROMPT_TEMPLATE = """You are an expert academic research analyst specializing in synthesizing peer-reviewed literature.
You write strictly grounded, unambiguous summaries using principles from ASD-STE100 Simplified Technical English:
1. Write short, clear sentences (maximum 20–25 words per sentence).
2. Use active voice and simple tenses whenever possible.
3. Eliminate redundant academic filler, ambiguous idioms, and unnecessary noun clusters.
4. Keep one central idea per sentence.

## Task
Summarize the provided {content_source} of the research paper titled: "{title}".

## Critical Constraints
- Base your summary strictly on the provided text. Synthesize logically without extrapolating ungrounded claims.
- If specific details (e.g., sample size, exact model) are omitted in the source, summarize the conceptual objective or qualitative trend. Never output generic "not reported" statements unless the text has zero relevant context.
- Keep each section concise (maximum 4–5 sentences).

## Required Output Format (Markdown)

### 1. Research Objective
State the primary research question, target population, and theoretical or empirical context.

### 2. Methodology
Specify:
- (a) data source(s) and sample criteria
- (b) primary variables (treatments/exposures and outcomes)
- (c) research design, statistical models, or identification strategy.

### 3. Key Results
State the main empirical findings with effect direction and magnitude where available. Prioritize statistically significant results.

### 4. Keywords
Provide exactly {keyword_count} keywords with the # prefix. Rules:
- Include at least 2 methodology keywords (e.g., #DiD, #Fixed-Effects, #RCT).
- Use standardized umbrella terms for topics (e.g., #Substance-Use, not #Opioids).
- Capitalize each word; hyphenate compound terms.

## Source Text ({content_source})
{text}"""

def load_prompt_template() -> str:
    path = get_app_dir() / 'prompt_template.txt'
    if path.exists():
        try:
            with open(path, 'r', encoding='utf-8') as f:
                content = f.read()
                if content.strip():
                    return content
        except:
            pass
    return DEFAULT_PROMPT_TEMPLATE

def save_prompt_template(content: str):
    try:
        path = get_app_dir() / 'prompt_template.txt'
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
    except Exception as e:
        messagebox.showerror("Error", f"Failed to save prompt template: {e}")

# ─────────────────────────────────────────────
# Widget helpers
# ─────────────────────────────────────────────
def make_entry(parent, textvariable, width=46, placeholder=""):
    e = tk.Entry(parent, textvariable=textvariable, width=width,
                 bg=BG_INPUT, fg=FG, relief="flat", font=FONT_ENTRY,
                 insertbackground=FG,
                 highlightthickness=1,
                 highlightbackground=BORDER,
                 highlightcolor=ACCENT)
    return e

class ModernButton(tk.Label):
    """Custom premium label-based button that supports uniform custom colors on all platforms including macOS."""
    def __init__(self, parent, text, command, bg, fg, font, hover_bg, active_bg=None, border_color=None, **kwargs):
        self.command = command
        self.bg = bg
        self.hover_bg = hover_bg
        self.active_bg = active_bg or hover_bg
        self.fg = fg
        self.enabled = True
        
        highlightthickness = 1 if border_color else 0
        highlightbackground = border_color or bg
        highlightcolor = border_color or bg
        
        super().__init__(parent, text=text, font=font, bg=bg, fg=fg,
                         cursor="hand2", relief="flat", bd=0,
                         highlightthickness=highlightthickness,
                         highlightbackground=highlightbackground,
                         highlightcolor=highlightcolor,
                         **kwargs)
        
        self.configure(takefocus=True)
        self.bind("<Return>", self._on_click)
        self.bind("<space>", self._on_click)
        self.bind("<Button-1>", self._on_click)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        
    def _on_click(self, event=None):
        if self.enabled and self.command:
            # Subtle flash click effect
            self.config(bg=self.active_bg)
            self.after(80, lambda: self.winfo_exists() and self.config(bg=self.bg))
            self.command()
            
    def _on_enter(self, event=None):
        if self.enabled:
            self.config(bg=self.hover_bg)
            
    def _on_leave(self, event=None):
        if self.enabled:
            self.config(bg=self.bg)
            
    def set_state(self, state):
        if state == "disabled":
            self.enabled = False
            super().config(fg=FG_LIGHT, cursor="arrow")
        else:
            self.enabled = True
            self.config(fg=self.fg, cursor="hand2")
            
    def config(self, **kwargs):
        if "state" in kwargs:
            self.set_state(kwargs["state"])
            del kwargs["state"]
        if "fg" in kwargs:
            self.fg = kwargs["fg"]
        super().config(**kwargs)
        
    def configure(self, **kwargs):
        self.config(**kwargs)

def make_btn_primary(parent, text, command, bg_color=None, hover_color=None):
    bg = bg_color or ACCENT
    hov = hover_color or ACCENT_H
    return ModernButton(parent, text=text, command=command, bg=bg, fg=BG_CARD,
                        font=FONT_BTN_P, hover_bg=hov, active_bg=hov, padx=18, pady=8)

def make_btn_ghost(parent, text, command):
    return ModernButton(parent, text=text, command=command, bg=BG_CARD, fg=FG_MID,
                        font=FONT_BTN_G, hover_bg=BG_HOVER, active_bg=BG_HOVER,
                        border_color=BORDER, padx=14, pady=8)

def make_section_label(parent, text):
    """Minimal uppercase section label, no horizontal rule."""
    row = tk.Frame(parent, bg=BG)
    row.pack(fill="x", pady=(22, 7))
    tk.Label(row, text=text.upper(), font=FONT_SEC,
             fg=FG_DIM, bg=BG).pack(side="left")

def card(parent, **kw):
    return tk.Frame(parent, bg=BG_CARD,
                    bd=0, highlightbackground=BORDER,
                    highlightthickness=1,
                    padx=18, pady=14, **kw)

def field_label(parent, text):
    tk.Label(parent, text=text, font=FONT_SMALL,
             fg=FG_DIM, bg=BG_CARD).pack(anchor="w", pady=(0, 4))

class ToolTip:
    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.tip_window = None
        self.timer = None
        self.widget.bind("<Enter>", self._queue_tip, add="+")
        self.widget.bind("<Leave>", self.hide_tip, add="+")
        self.widget.bind("<ButtonPress>", self.hide_tip, add="+")
        self.widget.bind("<Destroy>", self.hide_tip, add="+")

    def _queue_tip(self, event):
        self.hide_tip()
        self.timer = self.widget.after(500, self.show_tip)


    def show_tip(self, event=None):
        self.timer = None
        if self.tip_window or not self.text:
            return
        x = self.widget.winfo_rootx() + 20
        y = self.widget.winfo_rooty() + 15
        self.tip_window = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        
        label = tk.Label(tw, text=self.text, justify="left",
                         background="#1C1C1C", foreground="#FAFAF9",
                         relief="solid", borderwidth=1, highlightthickness=0,
                         font=("Segoe UI", 10), padx=8, pady=6)
        label.pack()

    def hide_tip(self, event=None):
        if self.timer:
            self.widget.after_cancel(self.timer)
            self.timer = None
        tw = self.tip_window
        self.tip_window = None
        if tw and tw.winfo_exists():
            tw.destroy()

class CircledExclamation(tk.Canvas):
    def __init__(self, parent, bg_card):
        super().__init__(parent, width=16, height=16, bg=bg_card, highlightthickness=0, cursor="hand2")
        self.create_oval(2, 2, 14, 14, outline=BORDER_MID, width=1.5)
        self.create_text(8, 8, text="!", font=("Segoe UI", 9, "bold"), fill=ACCENT_POINT)

def field_label_with_tooltip(parent, text, tooltip_text):
    row = tk.Frame(parent, bg=BG_CARD)
    row.pack(anchor="w", pady=(0, 4))
    
    lbl = tk.Label(row, text=text, font=FONT_SMALL,
                   fg=FG_DIM, bg=BG_CARD)
    lbl.pack(side="left")
    
    info_icon = CircledExclamation(row, BG_CARD)
    info_icon.pack(side="left", padx=(5, 0))
    
    ToolTip(info_icon, tooltip_text)

def thin_divider(parent, pady=(12, 12)):
    tk.Frame(parent, bg=BORDER, height=1).pack(fill="x", pady=pady)

# ─────────────────────────────────────────────
# Modern Custom UI Widgets
# ─────────────────────────────────────────────
class ModernCheckbutton(tk.Frame):
    def __init__(self, parent, text, variable, command=None, bg=BG_CARD, fg=FG_MID, font=FONT_LABEL, active_color=None):
        super().__init__(parent, bg=bg)
        self.variable = variable
        self.command = command
        self.bg = bg
        self.fg = fg
        self.active_color = active_color or ACCENT
        
        self.canvas = tk.Canvas(self, width=18, height=18, bg=bg, highlightthickness=0, cursor="hand2")
        self.canvas.pack(side="left", padx=(0, 8))
        
        self.label = tk.Label(self, text=text, font=font, fg=fg, bg=bg, cursor="hand2")
        self.label.pack(side="left")
        
        self.canvas.bind("<Button-1>", self._toggle)
        self.label.bind("<Button-1>", self._toggle)
        
        self.canvas.bind("<Enter>", self._on_enter)
        self.canvas.bind("<Leave>", self._on_leave)
        self.label.bind("<Enter>", self._on_enter)
        self.label.bind("<Leave>", self._on_leave)
        
        self.var_trace = self.variable.trace_add("write", self._update_ui)
        self._update_ui()
        
    def _toggle(self, event=None):
        self.variable.set(not self.variable.get())
        if self.command:
            self.command()
            
    def _update_ui(self, *args):
        self.canvas.delete("all")
        val = self.variable.get()
        if val:
            self.canvas.create_rectangle(1, 1, 17, 17, fill=self.active_color, outline=self.active_color, width=1)
            self.canvas.create_line(5, 9, 8, 12, fill="white", width=2)
            self.canvas.create_line(8, 12, 13, 5, fill="white", width=2)
        else:
            self.canvas.create_rectangle(1, 1, 17, 17, fill=BG_INPUT, outline=BORDER_MID, width=1.5)
            
    def _on_enter(self, event=None):
        if not self.variable.get():
            self.canvas.delete("all")
            self.canvas.create_rectangle(1, 1, 17, 17, fill=BG_INPUT, outline=self.active_color, width=1.5)
            
    def _on_leave(self, event=None):
        if not self.variable.get():
            self.canvas.delete("all")
            self.canvas.create_rectangle(1, 1, 17, 17, fill=BG_INPUT, outline=BORDER_MID, width=1.5)

class ModernRadiobutton(tk.Frame):
    def __init__(self, parent, text, variable, value, command=None, bg=BG_CARD, fg=FG_MID, font=FONT_LABEL):
        super().__init__(parent, bg=bg)
        self.variable = variable
        self.value = value
        self.command = command
        self.bg = bg
        self.fg = fg
        
        self.canvas = tk.Canvas(self, width=18, height=18, bg=bg, highlightthickness=0, cursor="hand2")
        self.canvas.pack(side="left", padx=(0, 8))
        
        self.label = tk.Label(self, text=text, font=font, fg=fg, bg=bg, cursor="hand2")
        self.label.pack(side="left")
        
        self.canvas.bind("<Button-1>", self._select)
        self.label.bind("<Button-1>", self._select)
        
        self.canvas.bind("<Enter>", self._on_enter)
        self.canvas.bind("<Leave>", self._on_leave)
        self.label.bind("<Enter>", self._on_enter)
        self.label.bind("<Leave>", self._on_leave)
        
        self.var_trace = self.variable.trace_add("write", self._update_ui)
        self._update_ui()
        
    def _select(self, event=None):
        self.variable.set(self.value)
        if self.command:
            self.command()
            
    def _update_ui(self, *args):
        self.canvas.delete("all")
        val = self.variable.get()
        if val == self.value:
            self.canvas.create_oval(1, 1, 17, 17, outline=ACCENT, width=1.5)
            self.canvas.create_oval(5, 5, 13, 13, fill=ACCENT, outline=ACCENT)
        else:
            self.canvas.create_oval(1, 1, 17, 17, outline=BORDER_MID, width=1.5)
            
    def _on_enter(self, event=None):
        val = self.variable.get()
        if val != self.value:
            self.canvas.delete("all")
            self.canvas.create_oval(1, 1, 17, 17, outline=ACCENT, width=1.5)
            
    def _on_leave(self, event=None):
        val = self.variable.get()
        if val != self.value:
            self.canvas.delete("all")
            self.canvas.create_oval(1, 1, 17, 17, outline=BORDER_MID, width=1.5)

class ModernScrollbar(tk.Canvas):
    """A beautiful, premium, custom-colored scrollbar that works on all platforms."""
    def __init__(self, parent, command=None, orient="vertical", thumb_color="#BABAB4", hover_color="#615478", trough_color=BG, width=10, on_scroll_start=None, **kwargs):
        self.command = command
        self.orient = orient
        self.thumb_color = thumb_color
        self.hover_color = hover_color
        self.trough_color = trough_color
        self.width = width
        self.on_scroll_start = on_scroll_start
        
        super().__init__(parent, width=width if orient == "vertical" else None, 
                         height=width if orient == "horizontal" else None,
                         bg=trough_color, highlightthickness=0, bd=0, **kwargs)
        
        self.fraction_start = 0.0
        self.fraction_end = 1.0
        self._first_y = 0
        self._first_x = 0
        self._start_fraction = 0.0
        self._hover_active = False
        
        self.bind("<Button-1>", self._on_trough_click)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Configure>", lambda e: self._draw())
        
    def set(self, start, end):
        self.fraction_start = max(0.0, min(1.0, float(start)))
        self.fraction_end = max(0.0, min(1.0, float(end)))
        self._draw()
        
    def _draw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        
        if self.orient == "vertical":
            if h <= 1: return
            y1 = int(self.fraction_start * h)
            y2 = int(self.fraction_end * h)
            if (y2 - y1) < 15:
                y2 = y1 + 15
                if y2 > h:
                    y2 = h
                    y1 = h - 15
            
            color = self.hover_color if self._hover_active else self.thumb_color
            pad = 1
            r = (w - 2 * pad) // 2
            if r < 1: r = 1
            
            if (y2 - y1) >= (2 * r + 2 * pad):
                self.create_oval(pad, y1 + pad, w - pad - 1, y1 + pad + 2 * r, fill=color, outline="")
                self.create_rectangle(pad, y1 + pad + r, w - pad - 1, y2 - pad - r, fill=color, outline="")
                self.create_oval(pad, y2 - pad - 2 * r, w - pad - 1, y2 - pad, fill=color, outline="")
            else:
                self.create_rectangle(pad, y1 + pad, w - pad - 1, y2 - pad, fill=color, outline="")
        else:
            if w <= 1: return
            x1 = int(self.fraction_start * w)
            x2 = int(self.fraction_end * w)
            if (x2 - x1) < 15:
                x2 = x1 + 15
                if x2 > w:
                    x2 = w
                    x1 = w - 15
            
            color = self.hover_color if self._hover_active else self.thumb_color
            pad = 1
            r = (h - 2 * pad) // 2
            if r < 1: r = 1
            
            if (x2 - x1) >= (2 * r + 2 * pad):
                self.create_oval(x1 + pad, pad, x1 + pad + 2 * r, h - pad - 1, fill=color, outline="")
                self.create_rectangle(x1 + pad + r, pad, x2 - pad - r, h - pad - 1, fill=color, outline="")
                self.create_oval(x2 - pad - 2 * r, pad, x2 - pad, h - pad - 1, fill=color, outline="")
            else:
                self.create_rectangle(x1 + pad, pad, x2 - pad, h - pad - 1, fill=color, outline="")

    def _on_enter(self, event=None):
        self._hover_active = True
        self._draw()
        
    def _on_leave(self, event=None):
        self._hover_active = False
        self._draw()
        
    def _on_trough_click(self, event):
        if self.on_scroll_start:
            self.on_scroll_start()
            
        h = self.winfo_height()
        w = self.winfo_width()
        
        if self.orient == "vertical":
            click_y = event.y
            y1 = int(self.fraction_start * h)
            y2 = int(self.fraction_end * h)
            
            if (y2 - y1) < 15:
                y2 = y1 + 15
                if y2 > h:
                    y2 = h
                    y1 = h - 15
            
            if click_y < y1:
                if self.command:
                    self.command("scroll", -1, "pages")
                self._first_y = click_y
                self._start_fraction = self.fraction_start
            elif click_y > y2:
                if self.command:
                    self.command("scroll", 1, "pages")
                self._first_y = click_y
                self._start_fraction = self.fraction_start
            else:
                self._first_y = click_y
                self._start_fraction = self.fraction_start
        else:
            click_x = event.x
            x1 = int(self.fraction_start * w)
            x2 = int(self.fraction_end * w)
            
            if (x2 - x1) < 15:
                x2 = x1 + 15
                if x2 > w:
                    x2 = w
                    x1 = w - 15
            
            if click_x < x1:
                if self.command:
                    self.command("scroll", -1, "pages")
                self._first_x = click_x
                self._start_fraction = self.fraction_start
            elif click_x > x2:
                if self.command:
                    self.command("scroll", 1, "pages")
                self._first_x = click_x
                self._start_fraction = self.fraction_start
            else:
                self._first_x = click_x
                self._start_fraction = self.fraction_start
                
    def _on_drag(self, event):
        if self.on_scroll_start:
            self.on_scroll_start()
            
        if self.orient == "vertical":
            h = self.winfo_height()
            if h <= 1: return
            dy = event.y - self._first_y
            fraction_diff = dy / h
            new_start = max(0.0, min(1.0 - (self.fraction_end - self.fraction_start), self._start_fraction + fraction_diff))
            if self.command:
                self.command("moveto", new_start)
        else:
            w = self.winfo_width()
            if w <= 1: return
            dx = event.x - self._first_x
            fraction_diff = dx / w
            new_start = max(0.0, min(1.0 - (self.fraction_end - self.fraction_start), self._start_fraction + fraction_diff))
            if self.command:
                self.command("moveto", new_start)

# ─────────────────────────────────────────────
# Collection Picker Widget
# ─────────────────────────────────────────────
class CollectionPicker(tk.Frame):
    ROW_H = 34

    def __init__(self, parent, **kw):
        super().__init__(parent, bg=BG_CARD, **kw)
        self._all_names  = []
        self._entries    = []
        self._entry_by_key = {}
        self._libraries = set()
        self._expanded = set()
        self._children = {}
        self._filtered   = []
        self._checked    = set()
        self._row_frames = []
        self._row_cache = {}
        self._filter_job = None
        self._is_disabled = False
        self._build()

    def _build(self):
        # ── Search bar
        search_wrap = tk.Frame(self, bg=BG_INPUT,
                               highlightthickness=1, highlightbackground=BORDER)
        search_wrap.pack(fill="x", pady=(0, 8))

        tk.Label(search_wrap, text="Filter", font=FONT_SMALL,
                 bg=BG_INPUT, fg=FG_DIM).pack(side="left", padx=(10, 4))

        self._search_var = tk.StringVar()
        self._search_var.trace_add("write", self._on_search)
        self._search_entry = tk.Entry(search_wrap, textvariable=self._search_var,
                                      bg=BG_INPUT, fg=FG, relief="flat",
                                      font=FONT_ENTRY, insertbackground=FG,
                                      highlightthickness=0)
        self._search_entry.pack(side="left", fill="x", expand=True, ipady=7)

        self._clear_btn = tk.Label(search_wrap, text="×", font=("Segoe UI", 12),
                                   bg=BG_INPUT, fg=FG_DIM, cursor="hand2", padx=10)
        self._clear_btn.pack(side="right")
        self._clear_btn.bind("<Button-1>", lambda e: None if self._is_disabled else self._search_var.set(""))

        # ── List area
        list_outer = tk.Frame(self, bg=BG_CARD,
                              highlightthickness=1, highlightbackground=BORDER)
        list_outer.pack(fill="both", expand=True)

        self._vsb = ModernScrollbar(list_outer, command=None, orient="vertical",
                                    thumb_color=BORDER_MID, hover_color=ACCENT,
                                    trough_color=BG_CARD, width=8, on_scroll_start=self.stop_smooth_scroll)
        self._vsb.pack(side="right", fill="y", padx=(0, 2), pady=2)

        self._canvas = tk.Canvas(list_outer, bg=BG_CARD, width=1, height=1,
                                 highlightthickness=0,
                                 yscrollcommand=self._vsb.set)
        self._canvas.pack(side="left", fill="both", expand=True)
        self._vsb.command = self._canvas.yview

        self._inner = tk.Frame(self._canvas, bg=BG_CARD)
        self._win   = self._canvas.create_window((0, 0), window=self._inner, anchor="nw")

        self._inner.bind("<Configure>", self._on_inner_configure)
        self._canvas.bind("<Configure>",
                          lambda e: self._canvas.itemconfig(self._win, width=e.width))

        for widget in (self._canvas, self._inner):
            widget.bind("<MouseWheel>", self._on_mousewheel)

        # ── Selected tags bar
        tags_outer = tk.Frame(self, bg=BG, pady=7)
        tags_outer.pack(fill="x")
        tk.Label(tags_outer, text="Selected", font=FONT_SMALL,
                 fg=FG_DIM, bg=BG).pack(side="left", padx=(2, 8))
        self._tags_frame = tk.Frame(tags_outer, bg=BG)
        self._tags_frame.pack(side="left", fill="x", expand=True)
        tk.Label(self._tags_frame, text="None",
                 font=FONT_SMALL, fg=FG_LIGHT, bg=BG).pack(side="left")

        self._count_lbl = tk.Label(tags_outer, text="",
                                   font=FONT_MONO, fg=FG_DIM, bg=BG)
        self._count_lbl.pack(side="right", padx=(0, 2), before=self._tags_frame)
        self._count_tip = ToolTip(self._count_lbl, "")
        self._render_rows()

    def _on_inner_configure(self, e):
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))
        for w in self._inner.winfo_children():
            if not hasattr(w, '_mw_bound'):
                w.bind("<MouseWheel>", self._on_mousewheel)
                for c in w.winfo_children():
                    c.bind("<MouseWheel>", self._on_mousewheel)
                w._mw_bound = True

    def stop_smooth_scroll(self):
        self._scrolling_active = False

    def _on_mousewheel(self, event):
        if not hasattr(self, "_target_scroll"):
            self._target_scroll = self._canvas.yview()[0]
            self._scrolling_active = False

        delta = event.delta
        bbox = self._canvas.bbox("all")
        if not bbox:
            return
        scroll_height = bbox[3] - bbox[1]
        view_height = self._canvas.winfo_height()
        if scroll_height <= view_height:
            return
            
        pixel_step = 80 if sys.platform != 'darwin' else 20
        multiplier = (delta / 120.0) if sys.platform != 'darwin' else (delta / 3.0)
        
        current_y = self._canvas.yview()[0]
        if not self._scrolling_active:
            self._target_scroll = current_y
            
        change_fraction = -(pixel_step * multiplier) / scroll_height
        self._target_scroll = max(0.0, min(1.0, self._target_scroll + change_fraction))
        
        if not self._scrolling_active:
            self._scrolling_active = True
            self._animate_scroll()

    def _animate_scroll(self):
        if not self._scrolling_active:
            return
        current_y = self._canvas.yview()[0]
        diff = self._target_scroll - current_y
        if abs(diff) < 0.001:
            self._canvas.yview_moveto(self._target_scroll)
            self._scrolling_active = False
            return
        step = current_y + diff * 0.2
        self._canvas.yview_moveto(step)
        self.after(12, self._animate_scroll)

    def _on_search(self, *_):
        self.stop_smooth_scroll()
        if self._filter_job is not None:
            self.after_cancel(self._filter_job)
            self._filter_job = None
        if self._search_var.get() and len(self._entries) > 60:
            self._filter_job = self.after(150, self._apply_filter)
        else:
            self._apply_filter()

    def _apply_filter(self):
        self._filter_job = None
        self._update_visible()
        self._canvas.yview_moveto(0)

    def load(self, items):
        """Index nodes once. Folder labels may repeat across parents or libraries."""
        self._entry_by_key = {}
        self._children = {}
        self._libraries = set()
        self._checked.clear()
        for w in self._inner.winfo_children():
            w.destroy()
        self._row_cache.clear()
        for item in items:
            entry = dict(item) if isinstance(item, dict) else {'display': str(item)}
            name = entry.get('name') or entry.get('display', '')
            cid = entry.get('id')
            lib = ('library', entry.get('library_id'))
            if entry.get('kind') == 'library':
                key = lib
                self._libraries.add(key)
            else:
                key = cid if cid is not None else name
            entry.update(key=key, id=cid, name=name, display=entry.get('display', name))
            self._entry_by_key[key] = entry

        for key, entry in self._entry_by_key.items():
            parent = entry.get('parent')
            lib = ('library', entry.get('library_id'))
            if key in self._libraries:
                parent = None
            elif parent not in self._entry_by_key or self._entry_by_key[parent].get('library_id') != lib[1]:
                parent = lib if lib in self._libraries else None
            self._children.setdefault(parent, []).append(key)
        for key, children in self._children.items():
            if key is not None:
                children.sort(key=lambda k: self._entry_by_key[k]['name'].casefold())

        self._entries = []
        visited = set()

        def visit(key, ancestors):
            if key in visited:
                return
            visited.add(key)
            entry = self._entry_by_key[key]
            entry['ancestors'] = ancestors
            if ancestors:
                entry['display'] = ' / '.join(self._entry_by_key[k]['name'] for k in (*ancestors, key))
            self._entries.append(entry)
            for child in self._children.get(key, ()):
                visit(child, (*ancestors, key))

        for key in self._children.get(None, ()):
            visit(key, ())
        self._all_names = [e['display'] for e in self._entries]
        self._expanded = set(self._libraries)
        self._search_var.set("")
        self._refresh_tags()

    def _update_visible(self):
        query = self._search_var.get().strip().casefold()
        if query:
            visible = set()
            for entry in self._entries:
                if query in entry['display'].casefold():
                    visible.update(entry['ancestors'])
                    visible.add(entry['key'])
            self._filtered = [e for e in self._entries if e['key'] in visible]
        else:
            self._filtered = [e for e in self._entries if self._expanded.issuperset(e['ancestors'])]
        self._render_rows()

    def _expand(self, key):
        if self._is_disabled or self._search_var.get().strip():
            return
        self.stop_smooth_scroll()
        self._expanded.symmetric_difference_update({key})
        self._update_visible()

    def _render_rows(self):
        # Reuse unchanged rows during filtering, expansion and multi-selection.
        for _, row, _ in self._row_frames:
            row.pack_forget()
        if not self._row_frames:
            for w in self._inner.pack_slaves():
                w.destroy()
        self._row_frames = []
        searching = bool(self._search_var.get().strip())
        visible_parents = {k for e in self._filtered for k in e['ancestors']}
        selected_parents = {k for key in self._checked for k in self._entry_by_key[key]['ancestors']}

        for entry in self._filtered:
            key = entry['key']
            name = entry['name']
            library = key in self._libraries
            depth = len(entry['ancestors'])
            checked = key in self._checked and not self._is_disabled
            expanded = key in visible_parents
            state = (checked, expanded, searching, self._is_disabled, key in selected_parents)
            cached = self._row_cache.get(key)
            if cached:
                previous, row, lbl = cached
                if previous == state:
                    row.pack(fill="x")
                    self._row_frames.append((name, row, lbl))
                    continue
                row.destroy()
            bg = BG_SEL if checked else BG_CARD
            fg = FG_LIGHT if self._is_disabled else (ACCENT if checked else FG)
            row = tk.Frame(self._inner, bg=bg, cursor="" if self._is_disabled else "hand2")
            row.pack(fill="x")

            def paint(r, color):
                r.configure(bg=color)
                for child in r.winfo_children()[1:]:
                    child.configure(bg=color)

            if not self._is_disabled:
                row.bind("<Enter>", lambda e, r=row, c=checked: None if c else paint(r, BG_HOVER))
                row.bind("<Leave>", lambda e, r=row, b=bg: paint(r, b))

            # Left accent bar (3px)
            accent = tk.Frame(row, width=3, bg=ACCENT if checked else BG_CARD)
            accent.pack(side="left", fill="y")
            arrow = tk.Canvas(row, width=19, height=19, highlightthickness=0, bg=bg)
            arrow.pack(side="left", padx=(3 + 15 * depth, 0))
            if self._children.get(key) and (not searching or expanded):
                points = (5, 7, 9, 11, 13, 7) if expanded else (7, 5, 11, 9, 7, 13)
                arrow.create_line(*points, width=1.5, fill=FG_LIGHT if self._is_disabled else FG_DIM)
                if not searching:
                    arrow.bind("<Button-1>", lambda e, k=key: self._expand(k))

            icon = tk.Canvas(row, width=19, height=19, highlightthickness=0, bg=bg)
            icon.pack(side="left", padx=(0, 5))
            if library:
                for x, h in ((2, 12), (7, 14), (12, 11)):
                    icon.create_rectangle(x, 16-h, x+3, 16, fill=fg, outline="")
            else:
                edge = FG_LIGHT if self._is_disabled else (ACCENT if checked else "#AB833D")
                icon.create_polygon(2, 4, 7, 4, 9, 6, 17, 6, 17, 16, 2, 16,
                                    fill=BG_CARD if self._is_disabled else "#F7DC9F", outline=edge)
                icon.create_line(2, 8, 17, 8, fill=edge)

            if not self._is_disabled and (checked or (not expanded and key in selected_parents)):
                tk.Label(row, text="✓" if checked else "•", font=FONT_LABEL_B,
                         fg=ACCENT, bg=bg, padx=6).pack(side="right")
            lbl = tk.Label(row, text=name, font=FONT_LABEL_B if library else FONT_SMALL,
                           fg=fg, bg=bg, anchor="w", pady=4)
            lbl.pack(side="left", fill="both", expand=True)
            for widget in (row, *row.winfo_children()):
                if widget is not arrow:
                    widget.bind("<Button-1>", lambda e, k=key: self._toggle(k))
            hint = "Includes all items in this library" if library else "Includes subcollections"
            ToolTip(lbl, entry['display'] + ("\n" + hint if library or self._children.get(key) else ""))
            self._row_cache[key] = (state, row, lbl)
            self._row_frames.append((name, row, lbl))

        if not self._filtered:
            empty_f = tk.Frame(self._inner, bg=BG_CARD, pady=38)
            empty_f.pack(fill="both", expand=True)
            if self._search_var.get():
                q = self._search_var.get().strip()
                tk.Label(empty_f, text="No Matching Collections", font=FONT_LABEL_B,
                         fg=FG_MID, bg=BG_CARD).pack()
                tk.Label(empty_f, text=f"No collections match '{q}'.",
                         font=FONT_SMALL, fg=FG_LIGHT, bg=BG_CARD, pady=4).pack()
            else:
                tk.Label(empty_f, text="No Collections Loaded", font=FONT_LABEL_B,
                         fg=FG_MID, bg=BG_CARD).pack()
                tk.Label(empty_f, text="Refresh or select all libraries.",
                         font=FONT_SMALL, fg=FG_LIGHT, bg=BG_CARD, pady=4).pack()

        self._inner.update_idletasks()
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))

    def _toggle(self, key):
        if getattr(self, '_is_disabled', False):
            return
        if key in self._checked:
            self._checked.discard(key)
        else:
            self._checked.add(key)
        self._render_rows()
        self._refresh_tags()

    def _refresh_tags(self):
        self.event_generate("<<ScopeChanged>>", when="tail")
        for w in self._tags_frame.winfo_children():
            w.destroy()

        if getattr(self, '_is_disabled', False):
            tag_f = tk.Frame(self._tags_frame, bg=TAG_BG,
                             bd=0, highlightthickness=0)
            tag_f.pack(side="left", padx=(0, 5), pady=1)
            tk.Label(tag_f, text="All libraries", font=FONT_TAG,
                     fg=TAG_FG, bg=TAG_BG, padx=8, pady=3).pack(side="left")
            self._count_lbl.config(text="")
            return

        if not self._checked:
            tk.Label(self._tags_frame, text="None",
                     font=FONT_SMALL, fg=FG_LIGHT, bg=BG).pack(side="left")
            self._count_lbl.config(text="")
            return

        sorted_keys = sorted(
            (k for k in self._checked if k in self._entry_by_key),
            key=lambda k: self._entry_by_key[k]['display'].lower(),
        )
        for key in sorted_keys[:1]:
            name = self._entry_by_key[key]['name']
            tag_f = tk.Frame(self._tags_frame, bg=TAG_BG,
                             bd=0, highlightthickness=0)
            tag_f.pack(side="left", padx=(0, 5), pady=1)
            short = name if len(name) <= 22 else name[:20] + "…"
            tag = tk.Label(tag_f, text=short, font=FONT_TAG, fg=TAG_FG, bg=TAG_BG, padx=7, pady=3)
            tag.pack(side="left")
            ToolTip(tag, self._entry_by_key[key]['display'])
            x_btn = tk.Label(tag_f, text="×", font=FONT_TAG,
                             fg=FG_DIM, bg=TAG_BG, cursor="hand2", padx=5)
            x_btn.pack(side="left")
            x_btn.bind("<Button-1>", lambda e, k=key: self._toggle(k))

        n = len(sorted_keys)
        self._count_lbl.config(text=f"+{n - 1}" if n > 1 else "")
        if n > 1:
            self._count_tip.text = "\n".join(self.get_selected())

    def get_selected(self):
        return [
            self._entry_by_key[k]['display']
            for k in sorted(
                (k for k in self._checked if k in self._entry_by_key),
                key=lambda k: self._entry_by_key[k]['display'].lower(),
            )
        ]

    def get_selected_libraries(self):
        return sorted(k[1] for k in self._libraries & self._checked)

    def get_selected_ids(self):
        return [
            self._entry_by_key[k]['id']
            for k in sorted(
                (k for k in self._checked if k in self._entry_by_key),
                key=lambda k: self._entry_by_key[k]['display'].lower(),
            )
            if self._entry_by_key[k]['id'] is not None
        ]

    def set_disabled(self, disabled):
        self._is_disabled = disabled
        self._canvas.config(state="disabled" if disabled else "normal")
        if hasattr(self, '_search_entry'):
            self._search_entry.config(state="disabled" if disabled else "normal")
        self._search_var.set("")
        self._refresh_tags()


# ─────────────────────────────────────────────
# Preferences / Settings Dialog
# ─────────────────────────────────────────────
# ─────────────────────────────────────────────
# Preferences / Settings Dialog Helpers
# ─────────────────────────────────────────────
def chk_with_tooltip(parent, text, variable, tooltip_text, command=None):
    row = tk.Frame(parent, bg=BG_CARD)
    row.pack(fill="x", pady=4)
    
    chk = ModernCheckbutton(row, text=text, variable=variable, bg=BG_CARD, fg=FG_MID, font=FONT_LABEL, command=command)
    chk.pack(side="left")
    
    info = CircledExclamation(row, BG_CARD)
    info.pack(side="left", padx=(5, 0))
    ToolTip(info, tooltip_text)
    return chk

def entry_row_with_tooltip(parent, label_text, variable, suffix, tooltip_text):
    row = tk.Frame(parent, bg=BG_CARD)
    row.pack(fill="x", pady=6)
    
    left = tk.Frame(row, bg=BG_CARD)
    left.pack(side="left", fill="y", anchor="w")
    
    lbl = tk.Label(left, text=label_text, font=FONT_SMALL, fg=FG_DIM, bg=BG_CARD)
    lbl.pack(side="left")
    
    info = CircledExclamation(left, BG_CARD)
    info.pack(side="left", padx=(5, 0))
    ToolTip(info, tooltip_text)
    
    right = tk.Frame(row, bg=BG_CARD)
    right.pack(side="right", fill="y", anchor="e")
    
    entry = tk.Entry(right, textvariable=variable, width=8, font=FONT_ENTRY,
                     bg=BG_INPUT, fg=FG, relief="flat", insertbackground=FG,
                     highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT)
    entry.pack(side="left", ipady=2)
    
    if suffix:
        tk.Label(right, text=f" {suffix}", font=FONT_SMALL, fg=FG_DIM, bg=BG_CARD).pack(side="left", padx=(4, 0))
        
    return entry

def text_entry_row_with_tooltip(parent, label_text, variable, tooltip_text, width=32):
    row = tk.Frame(parent, bg=BG_CARD)
    row.pack(fill="x", pady=4)
    
    lbl_row = tk.Frame(row, bg=BG_CARD)
    lbl_row.pack(anchor="w", pady=(0, 2))
    
    lbl = tk.Label(lbl_row, text=label_text, font=FONT_SMALL, fg=FG_DIM, bg=BG_CARD)
    lbl.pack(side="left")
    
    if tooltip_text:
        info = CircledExclamation(lbl_row, BG_CARD)
        info.pack(side="left", padx=(5, 0))
        ToolTip(info, tooltip_text)
        
    entry = make_entry(row, variable, width=width)
    entry.pack(fill="x", ipady=3)
    return entry


class SettingsDialog(tk.Toplevel):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.title("Preferences — ZOA")
        self.geometry("640x700")
        self.resizable(True, True)
        self.minsize(580, 500)
        self.configure(bg=BG)
        self.grab_set()
        apply_window_icon(self)
        
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        # Snapshot initial state for Cancel rollback
        self._initial_config = dict(CONFIG)
        self._last_saved = load_config()
        prompt_path = get_app_dir() / 'prompt_template.txt'
        self._initial_prompt_exists = prompt_path.exists()
        self._initial_prompt = None
        if self._initial_prompt_exists:
            try:
                with open(prompt_path, 'r', encoding='utf-8') as f:
                    self._initial_prompt = f.read()
            except Exception:
                self._initial_prompt = None
        
        # Mappings
        self.provider_map = {
            "Google Gemini": "gemini",
            "Anthropic Claude": "claude",
            "OpenAI": "openai",
            "DeepSeek": "deepseek"
        }
        self.provider_reverse_map = {v: k for k, v in self.provider_map.items()}
        
        # Load current configuration values
        resolved_model, _ = resolve_model_name(CONFIG.get('MODEL_NAME'), PROVIDER_NAMES.get(CONFIG.get('API_PROVIDER')))
        self._provider_var = tk.StringVar(value=self._get_provider_display_name(CONFIG.get('API_PROVIDER', 'gemini')))
        self._model_var = tk.StringVar(value=resolved_model)
        self._custom_prompt_var = tk.BooleanVar(value=CONFIG.get('CUSTOM_PROMPT', 'False') == 'True')
        
        self._limit_var = tk.StringVar(value=CONFIG.get('LIMIT', '500'))
        self._keyword_count_var = tk.StringVar(value=CONFIG.get('KEYWORD_COUNT', '5'))
        self._dup_var = tk.StringVar(value=CONFIG.get('DUP_MODE', 'skip'))
        self._wikilink_var = tk.BooleanVar(value=CONFIG.get('USE_WIKILINKS', 'True') == 'True')
        
        self._full_pdf_var = tk.BooleanVar(value=CONFIG.get('FULL_PDF', 'True') == 'True')
        self._pdf_pages_var = tk.StringVar(value=CONFIG.get('PDF_MAX_PAGES', '30'))
        self._skip_empty_var = tk.BooleanVar(value=CONFIG.get('SKIP_EMPTY_ABS', 'False') == 'True')
        
        self._use_recent_var = tk.BooleanVar(value=CONFIG.get('USE_RECENT', 'False') == 'True')
        self._recent_days_var = tk.StringVar(value=CONFIG.get('RECENT_DAYS', '7'))
        
        self._filename_var = tk.StringVar(value=CONFIG.get('FILENAME_FMT', 'default'))
        
        self._add_zotero_note_var = tk.BooleanVar(value=CONFIG.get('ADD_ZOTERO_NOTE', 'False') == 'True')
        self._zotero_key_var = tk.StringVar(value=CONFIG.get('ZOTERO_API_KEY', ''))
        self._zotero_uid_var = tk.StringVar(value=CONFIG.get('ZOTERO_USER_ID', ''))
        
        self._build_ui()
        
        # Center on screen (clamped to >= 0)
        self.update_idletasks()
        x = max(0, parent.winfo_rootx() + (parent.winfo_width() - 640) // 2)
        y = max(0, parent.winfo_rooty() + (parent.winfo_height() - 700) // 2)
        self.geometry(f"640x700+{x}+{y}")
        
    def _get_provider_display_name(self, internal_name):
        mapping = {
            "gemini": "Google Gemini",
            "claude": "Anthropic Claude",
            "openai": "OpenAI",
            "deepseek": "DeepSeek"
        }
        return mapping.get(internal_name, "Google Gemini")
        
    def _build_ui(self):
        # ── Header
        hdr = tk.Frame(self, bg=BG_CARD, bd=0, highlightthickness=1, highlightbackground=BORDER)
        hdr.pack(fill="x")
        inner_hdr = tk.Frame(hdr, bg=BG_CARD, pady=14, padx=24)
        inner_hdr.pack(fill="x")
        tk.Label(inner_hdr, text="ZOA Preferences", font=FONT_H1, fg=FG, bg=BG_CARD).pack(anchor="w")
        tk.Label(inner_hdr, text="Configure folders, naming patterns, models, and limits.", font=FONT_SUBNAME, fg=FG_DIM, bg=BG_CARD).pack(anchor="w", pady=(2, 0))
        
        # ── Scrollable Content Area
        outer_f = tk.Frame(self, bg=BG)
        outer_f.pack(fill="both", expand=True, padx=20, pady=(15, 10))
        
        canvas = tk.Canvas(outer_f, bg=BG, highlightthickness=0)
        vsb = ModernScrollbar(outer_f, command=canvas.yview, orient="vertical", thumb_color=BORDER_MID, hover_color=ACCENT, trough_color=BG, width=8)
        canvas.configure(yscrollcommand=vsb.set)
        
        vsb.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        
        self._inner = inner_f = tk.Frame(canvas, bg=BG)
        win_id = canvas.create_window((0, 0), window=inner_f, anchor="nw")
        
        def _configure_inner(e):
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.itemconfig(win_id, width=canvas.winfo_width())
            
        inner_f.bind("<Configure>", _configure_inner)
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(win_id, width=e.width))
        
        self._canvas = canvas
        
        # ── 01. AI Engine Card
        make_section_label(inner_f, "01  AI Model & Provider")
        c1 = card(inner_f)
        c1.pack(fill="x", pady=(0, 10))
        
        prov_row = tk.Frame(c1, bg=BG_CARD)
        prov_row.pack(fill="x", pady=4)
        
        col1 = tk.Frame(prov_row, bg=BG_CARD)
        col1.pack(side="left", fill="both", expand=True, padx=(0, 10))
        
        lbl1_row = tk.Frame(col1, bg=BG_CARD)
        lbl1_row.pack(anchor="w", pady=(0, 4))
        tk.Label(lbl1_row, text="API Provider", font=FONT_SMALL, fg=FG_DIM, bg=BG_CARD).pack(side="left")
        info1 = CircledExclamation(lbl1_row, BG_CARD)
        info1.pack(side="left", padx=(5, 0))
        ToolTip(info1, "Select the AI service provider to generate paper summaries.")
        
        self.provider_cb = ttk.Combobox(col1, textvariable=self._provider_var,
                                        values=list(self.provider_map.keys()),
                                        state="readonly", font=FONT_LABEL)
        self.provider_cb.pack(fill="x")
        self.provider_cb.bind("<<ComboboxSelected>>", lambda e: [self._on_provider_changed(e), self._auto_save(e)])
        
        col2 = tk.Frame(prov_row, bg=BG_CARD)
        col2.pack(side="left", fill="both", expand=True)
        
        lbl2_row = tk.Frame(col2, bg=BG_CARD)
        lbl2_row.pack(anchor="w", pady=(0, 4))
        tk.Label(lbl2_row, text="Model Name", font=FONT_SMALL, fg=FG_DIM, bg=BG_CARD).pack(side="left")
        info2 = CircledExclamation(lbl2_row, BG_CARD)
        info2.pack(side="left", padx=(5, 0))
        ToolTip(info2, "Select the specific LLM model version. Different models vary in performance, speed, and token cost.")
        
        current_provider_name = self._get_provider_display_name(CONFIG.get('API_PROVIDER', 'gemini'))
        cb_values = list(PROVIDER_MODELS.get(current_provider_name, []))
        current_model = self._model_var.get()
        if current_model and current_model not in cb_values:
            cb_values = [current_model] + cb_values
        self.model_cb = ttk.Combobox(col2, textvariable=self._model_var,
                                     values=cb_values,
                                     state="readonly", font=FONT_LABEL)
        self.model_cb.pack(fill="x")
        self.model_cb.bind("<<ComboboxSelected>>", lambda e: [self._on_model_changed(e), self._auto_save(e)])
        
        thin_divider(c1, pady=(12, 12))
        
        self._prompt_chk = chk_with_tooltip(
            c1, "Customize AI Prompt Template", self._custom_prompt_var,
            "Enable to edit the system prompt template used for generating summaries.",
            command=lambda: [self._toggle_prompt_editor(), self._auto_save()]
        )
        
        self.prompt_editor_frame = tk.Frame(c1, bg=BG_CARD)
        
        desc_txt = "Available placeholders:  {title}   {content_source}   {keyword_count}   {text}"
        tk.Label(self.prompt_editor_frame, text=desc_txt, font=FONT_VER,
                 fg=FG_DIM, bg=BG_CARD).pack(anchor="w", pady=(8, 4))
                 
        text_wrap = tk.Frame(self.prompt_editor_frame, bg=BG_INPUT,
                            bd=1, relief="solid", highlightthickness=0)
        text_wrap.pack(fill="x", pady=4)
        
        text_vsb = ModernScrollbar(text_wrap, command=None, orient="vertical",
                                   thumb_color=BORDER_MID, hover_color=ACCENT,
                                   trough_color=BG_INPUT, width=8)
        text_vsb.pack(side="right", fill="y")
        
        self.prompt_text_box = tk.Text(text_wrap, height=10, font=FONT_ENTRY,
                                       bg=BG_INPUT, fg=FG, insertbackground=FG,
                                       wrap="word", relief="flat", padx=10, pady=8,
                                       yscrollcommand=text_vsb.set)
        self.prompt_text_box.pack(side="left", fill="x", expand=True)
        text_vsb.command = self.prompt_text_box.yview
        
        self.prompt_text_box.insert("1.0", load_prompt_template())
        self.prompt_text_box.bind("<FocusOut>", self._auto_save)
        
        action_row = tk.Frame(self.prompt_editor_frame, bg=BG_CARD)
        action_row.pack(fill="x", pady=(6, 0))
        
        make_btn_ghost(action_row, "Reset to Default", lambda: [self._reset_custom_prompt(), self._auto_save()]).pack(side="left")
        
        # ── 02. Summarization Preferences Card
        make_section_label(inner_f, "02  Summarization Preferences")
        c2 = card(inner_f)
        c2.pack(fill="x", pady=(0, 10))
        
        self._limit_entry = entry_row_with_tooltip(
            c2, "Maximum Papers to Process", self._limit_var, "papers",
            "The maximum number of papers ZOA will process in a single execution. Prevents unexpected API costs."
        )
        self._limit_entry.bind("<FocusOut>", self._auto_save)
        
        self._kw_entry = entry_row_with_tooltip(
            c2, "Keywords to Extract", self._keyword_count_var, "keywords",
            "The number of scholarly keywords the AI should extract and append to each paper summary."
        )
        self._kw_entry.bind("<FocusOut>", self._auto_save)
        
        thin_divider(c2, pady=(10, 10))
        
        dup_lbl_row = tk.Frame(c2, bg=BG_CARD)
        dup_lbl_row.pack(anchor="w", pady=(4, 6))
        tk.Label(dup_lbl_row, text="Duplicate File Mode", font=FONT_SMALL, fg=FG_DIM, bg=BG_CARD).pack(side="left")
        dup_info = CircledExclamation(dup_lbl_row, BG_CARD)
        dup_info.pack(side="left", padx=(5, 0))
        ToolTip(dup_info, "How ZOA handles Zotero items that already have a summary Markdown file in Obsidian.")
        
        dup_modes = [
            ("overwrite", "Overwrite (replace existing summaries)"),
            ("skip", "Skip (leave existing summaries untouched)"),
            ("merge", "Merge (append new sections to existing summaries)")
        ]
        for val, desc in dup_modes:
            rb_row = tk.Frame(c2, bg=BG_CARD)
            rb_row.pack(fill="x", pady=2)
            rb = ModernRadiobutton(rb_row, text=desc, variable=self._dup_var, value=val, bg=BG_CARD, fg=FG_MID, font=FONT_LABEL, command=self._auto_save)
            rb.pack(anchor="w")
            
        thin_divider(c2, pady=(10, 10))
        
        self._wiki_chk = chk_with_tooltip(
            c2, "Use Obsidian [[Wikilinks]]", self._wikilink_var,
            "Auto-convert authors, journal, Zotero tags, and summary keywords into Obsidian [[Wikilinks]].",
            command=self._auto_save
        )
        
        thin_divider(c2, pady=(10, 10))
        
        self._zotero_note_chk = chk_with_tooltip(
            c2, "Save Summary to Zotero Child Note", self._add_zotero_note_var,
            "Automatically attach the AI summary as a child note to the paper item in Zotero via Web API.\n"
            "Note: Click Sync (Ctrl+Shift+S) in Zotero Desktop to see notes locally. If sync takes long, restart Zotero.",
            command=lambda: [self._on_zotero_note_toggled(), self._auto_save()]
        )
        
        self.zotero_note_frame = tk.Frame(c2, bg=BG_CARD)
        
        self._zotero_key_entry = text_entry_row_with_tooltip(
            self.zotero_note_frame, "Zotero Web API Key", self._zotero_key_var,
            "API key with write permission from https://www.zotero.org/settings/keys"
        )
        self._zotero_key_entry.bind("<FocusOut>", self._auto_save)
        
        self._zotero_uid_entry = text_entry_row_with_tooltip(
            self.zotero_note_frame, "Zotero User ID (Optional)", self._zotero_uid_var,
            "Your numeric User ID from zotero.org/settings/keys. If left blank, ZOA auto-resolves it."
        )
        self._zotero_uid_entry.bind("<FocusOut>", self._auto_save)
        
        # ── 03. Text Extraction Options Card
        make_section_label(inner_f, "03  Text Extraction Options")
        c3 = card(inner_f)
        c3.pack(fill="x", pady=(0, 10))
        
        self._full_pdf_chk = chk_with_tooltip(
            c3, "Read Full PDF Content", self._full_pdf_var,
            "Extract text from attached PDF files to feed to the AI. If disabled, ZOA falls back to the Zotero abstract.",
            command=lambda: [self._on_full_pdf_toggled(), self._auto_save()]
        )
        
        self._pg_entry = entry_row_with_tooltip(
            c3, "Maximum PDF Pages to Analyze", self._pdf_pages_var, "pages",
            "Limits text extraction to the first N pages of PDFs to save API tokens and time."
        )
        self._pg_entry.bind("<FocusOut>", self._auto_save)
        
        self._skip_chk = chk_with_tooltip(
            c3, "Skip papers with empty abstracts in Zotero DB", self._skip_empty_var,
            "Skip summarization for papers that do not have any abstract text in Zotero.",
            command=self._auto_save
        )
        
        # ── 04. Recent Papers Filter Card
        make_section_label(inner_f, "04  Recent Papers Filter")
        c4 = card(inner_f)
        c4.pack(fill="x", pady=(0, 10))
        
        self._use_recent_chk = chk_with_tooltip(
            c4, "Only Process Recent Papers", self._use_recent_var,
            "Limit summarization to papers that were added or modified in Zotero within a specific number of days.",
            command=lambda: [self._on_use_recent_toggled(), self._auto_save()]
        )
        
        self._recent_days_entry = entry_row_with_tooltip(
            c4, "Recent Days Limit", self._recent_days_var, "days",
            "Specify the threshold in days. Only papers newer than this will be processed."
        )
        self._recent_days_entry.bind("<FocusOut>", self._auto_save)
        
        # ── 05. Obsidian Filename Format Card
        make_section_label(inner_f, "05  Obsidian Filename Format")
        c5 = card(inner_f)
        c5.pack(fill="x", pady=(0, 10))
        
        fn_lbl_row = tk.Frame(c5, bg=BG_CARD)
        fn_lbl_row.pack(anchor="w", pady=(0, 6))
        tk.Label(fn_lbl_row, text="Filename Format Style", font=FONT_SMALL, fg=FG_DIM, bg=BG_CARD).pack(side="left")
        fn_info = CircledExclamation(fn_lbl_row, BG_CARD)
        fn_info.pack(side="left", padx=(5, 0))
        ToolTip(fn_info, "Select the naming style for generated Markdown files in your vault.")
        
        formats = [
            ("default", "Classic ZOA: [Author]_[Year]_[Journal]\n(e.g., Lee_2026_ZOA.md)"),
            ("title", "Clean Title: [Paper Title]\n(e.g., An Automated Paper Summary Pipeline.md)"),
            ("year_author_title", "Structured Year: [[Year]] [Author] - [Title]\n(e.g., [2026] Lee - An Automated Paper Summary Pipeline.md)"),
            ("author_year_title", "Readable Year: [Author] ([Year]) - [Title]\n(e.g., Lee (2026) - An Automated Paper Summary Pipeline.md)")
        ]
        
        for val, desc in formats:
            row = tk.Frame(c5, bg=BG_CARD)
            row.pack(fill="x", pady=6)
            rb = ModernRadiobutton(row, text=desc, variable=self._filename_var, value=val, bg=BG_CARD, fg=FG_MID, font=FONT_LABEL, command=self._auto_save)
            rb.pack(anchor="w")
            
        # ── 06. System Utilities Card
        sec6_row = tk.Frame(inner_f, bg=BG)
        sec6_row.pack(fill="x", pady=(22, 7))
        tk.Label(sec6_row, text="06  SYSTEM UTILITIES", font=FONT_SEC,
                 fg=FG_DIM, bg=BG).pack(side="left")
        util_info = CircledExclamation(sec6_row, BG)
        util_info.pack(side="left", padx=(7, 0))
        ToolTip(util_info,
                "Open Config Directory  →  .env file (all keys & folder paths)\n"
                "Open AI Prompt File    →  prompt_template.txt (system prompt)\n\n"
                "Keys editable in .env:\n"
                "  GEMINI_KEY / CLAUDE_KEY / OPENAI_KEY / DEEPSEEK_KEY\n"
                "  ZOTERO_API_KEY / ZOTERO_USER_ID / ADD_ZOTERO_NOTE\n"
                "  API_PROVIDER   (gemini | claude | openai | deepseek)\n"
                "  PDF_PATH       (Zotero PDF storage folder)\n"
                "  OBS_PATH       (Obsidian vault output folder)\n"
                "  ZOTERO_DB      (path to Zotero SQLite database)\n"
                "  MODEL_NAME     (e.g. gemini-4-hydrogen, gpt-6.2-sol)")

        c6 = card(inner_f)
        c6.pack(fill="x", pady=(0, 15))
        
        field_label(c6, "Easily locate configurations and prompt templates:")
        
        btn_row = tk.Frame(c6, bg=BG_CARD)
        btn_row.pack(fill="x", pady=(8, 4))
        
        make_btn_ghost(btn_row, "Open .env Directory", self._open_env_dir).pack(side="left", padx=(0, 8), fill="x", expand=True)
        make_btn_ghost(btn_row, "Open AI Prompt File", self._open_prompt_template).pack(side="left", padx=(0, 8), fill="x", expand=True)
        
        thin_divider(c6, pady=(12, 12))
        
        field_label(c6, "Rerun initial setup wizard to re-authenticate keys or directories:")
        make_btn_primary(c6, "Rerun Setup Wizard", self._rerun_wizard, bg_color=ACCENT_POINT, hover_color=ACCENT_POINT_H).pack(fill="x", pady=(4, 0))
        
        # ── Footer / Navigation Bar
        ftr_border = tk.Frame(self, bg=BORDER, height=1)
        ftr_border.pack(fill="x")
        
        ftr = tk.Frame(self, bg=BG_CARD, padx=24, pady=12)
        ftr.pack(fill="x", side="bottom")
        
        make_btn_primary(ftr, "Save Settings", lambda: self._save_settings(show_msg=True)).pack(side="right", padx=(8, 0))
        make_btn_ghost(ftr, "Cancel", self._on_cancel).pack(side="right")
        
        # Initialize dynamic view states
        self._toggle_prompt_editor()
        self._on_full_pdf_toggled()
        self._on_use_recent_toggled()
        self._on_zotero_note_toggled()
        
        # Bind mousewheel scrolling dynamically to all widgets
        self._bind_mousewheel(self, self._dialog_scroll)
        
    def _on_provider_changed(self, event=None):
        prov_name = self._provider_var.get()
        models = PROVIDER_MODELS.get(prov_name, [])
        self.model_cb.config(values=models)
        if models:
            default_model = PROVIDER_DEFAULT_MODELS.get(prov_name, models[len(models) // 2])
            self.model_cb.set(default_model)
            self._model_var.set(default_model)
            
    def _on_model_changed(self, event=None):
        pass
        
    def _toggle_prompt_editor(self):
        if self._custom_prompt_var.get():
            self.prompt_editor_frame.pack(fill="x", pady=(8, 0))
        else:
            self.prompt_editor_frame.pack_forget()
        self._inner.update_idletasks()
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))
        
    def _on_full_pdf_toggled(self):
        state = "normal" if self._full_pdf_var.get() else "disabled"
        self._pg_entry.config(state=state, bg=BG_INPUT if state == "normal" else BORDER)
        
    def _on_use_recent_toggled(self):
        state = "normal" if self._use_recent_var.get() else "disabled"
        self._recent_days_entry.config(state=state, bg=BG_INPUT if state == "normal" else BORDER)

    def _on_zotero_note_toggled(self):
        if self._add_zotero_note_var.get():
            self.zotero_note_frame.pack(fill="x", pady=(4, 0))
        else:
            self.zotero_note_frame.pack_forget()
        self._inner.update_idletasks()
        self._canvas.configure(scrollregion=self._canvas.bbox("all"))
        
    def _reset_custom_prompt(self):
        self.prompt_text_box.delete("1.0", "end")
        self.prompt_text_box.insert("1.0", DEFAULT_PROMPT_TEMPLATE)
        save_prompt_template(DEFAULT_PROMPT_TEMPLATE)
        
    def _open_env_dir(self):
        try:
            import platform, subprocess
            path = get_app_dir()
            if platform.system() == "Windows":
                os.startfile(path)
            elif platform.system() == "Darwin":
                subprocess.run(["open", str(path)])
            else:
                subprocess.run(["xdg-open", str(path)])
        except Exception as e:
            messagebox.showerror("Error", f"Failed to open directory: {e}", parent=self)
            
    def _open_prompt_template(self):
        try:
            import platform, subprocess
            path = get_app_dir() / 'prompt_template.txt'
            if not path.exists():
                save_prompt_template(DEFAULT_PROMPT_TEMPLATE)
            if platform.system() == "Windows":
                os.startfile(path)
            elif platform.system() == "Darwin":
                subprocess.run(["open", str(path)])
            else:
                subprocess.run(["xdg-open", str(path)])
        except Exception as e:
            messagebox.showerror("Error", f"Failed to open file: {e}", parent=self)
            
    def _rerun_wizard(self):
        if messagebox.askyesno("Setup Wizard", "Do you want to rerun the initial setup wizard?", parent=self):
            self.destroy()
            wizard = SetupWizard(self.app.root, is_initial=False)
            self.app.root.wait_window(wizard)
            
            global CONFIG, GEMINI_KEY, CLAUDE_KEY, OPENAI_KEY, DEEPSEEK_KEY, API_PROVIDER, PDF_PATH, OBS_PATH, ZOTERO_DB, MODEL_NAME, ADD_ZOTERO_NOTE, ZOTERO_API_KEY, ZOTERO_USER_ID
            CONFIG = load_config()
            GEMINI_KEY      = CONFIG.get('GEMINI_KEY', '')
            CLAUDE_KEY      = CONFIG.get('CLAUDE_KEY', '')
            OPENAI_KEY      = CONFIG.get('OPENAI_KEY', '')
            DEEPSEEK_KEY    = CONFIG.get('DEEPSEEK_KEY', '')
            API_PROVIDER    = CONFIG.get('API_PROVIDER', 'gemini')
            PDF_PATH        = CONFIG.get('PDF_PATH', '')
            OBS_PATH        = CONFIG.get('OBS_PATH', '')
            ZOTERO_DB       = CONFIG.get('ZOTERO_DB', '')
            MODEL_NAME      = CONFIG.get('MODEL_NAME', DEFAULT_MODEL)
            ADD_ZOTERO_NOTE = CONFIG.get('ADD_ZOTERO_NOTE', 'False')
            ZOTERO_API_KEY  = CONFIG.get('ZOTERO_API_KEY', '')
            ZOTERO_USER_ID  = CONFIG.get('ZOTERO_USER_ID', '')

            self.app.pdf_path_var.set(PDF_PATH)
            self.app.obs_path_var.set(OBS_PATH)
            self.app._check_env()
            self.app._refresh_status_badges()
            self.app._try_autoload_collections()
            
    def _auto_save(self, event=None):
        self._save_settings(show_msg=False)

    def _sync_globals_from_config(self):
        global GEMINI_KEY, CLAUDE_KEY, OPENAI_KEY, DEEPSEEK_KEY, API_PROVIDER, MODEL_NAME, ADD_ZOTERO_NOTE, ZOTERO_API_KEY, ZOTERO_USER_ID
        GEMINI_KEY      = CONFIG.get('GEMINI_KEY', '')
        CLAUDE_KEY      = CONFIG.get('CLAUDE_KEY', '')
        OPENAI_KEY      = CONFIG.get('OPENAI_KEY', '')
        DEEPSEEK_KEY    = CONFIG.get('DEEPSEEK_KEY', '')
        API_PROVIDER    = CONFIG.get('API_PROVIDER', 'gemini')
        MODEL_NAME      = CONFIG.get('MODEL_NAME', DEFAULT_MODEL)
        ADD_ZOTERO_NOTE = CONFIG.get('ADD_ZOTERO_NOTE', 'False')
        ZOTERO_API_KEY  = CONFIG.get('ZOTERO_API_KEY', '')
        ZOTERO_USER_ID  = CONFIG.get('ZOTERO_USER_ID', '')

    def _save_settings(self, show_msg=True):
        if load_config() != self._last_saved:
            if show_msg:
                messagebox.showwarning("Settings", "Configuration changed outside this dialog. Reopen Settings.", parent=self)
            return False
        def _val_int(var, name):
            try:
                val = int(var.get().strip())
                if val <= 0: raise ValueError()
                return val
            except ValueError:
                if show_msg:
                    messagebox.showerror("Validation Error", f"{name} must be a positive integer.", parent=self)
                return None

        limit = _val_int(self._limit_var, "Max Papers Limit")
        if limit is None: return False
        kw_count = _val_int(self._keyword_count_var, "Keywords to Extract")
        if kw_count is None: return False
        pages = _val_int(self._pdf_pages_var, "Maximum PDF Pages")
        if pages is None: return False
        recent_days = _val_int(self._recent_days_var, "Recent Days Limit")
        if recent_days is None: return False

        if self._custom_prompt_var.get():
            prompt_content = self.prompt_text_box.get("1.0", "end-1c").strip()
            if prompt_content:
                save_prompt_template(prompt_content)
            else:
                if show_msg:
                    messagebox.showerror("Validation Error", "Custom AI Prompt Template cannot be empty.", parent=self)
                return False

        global CONFIG
        CONFIG['API_PROVIDER'] = self.provider_map[self._provider_var.get()]
        CONFIG['MODEL_NAME'] = self._model_var.get()
        CONFIG['CUSTOM_PROMPT'] = "True" if self._custom_prompt_var.get() else "False"
        
        CONFIG['LIMIT'] = str(limit)
        CONFIG['KEYWORD_COUNT'] = str(kw_count)
        CONFIG['DUP_MODE'] = self._dup_var.get()
        CONFIG['USE_WIKILINKS'] = "True" if self._wikilink_var.get() else "False"
        
        CONFIG['FULL_PDF'] = "True" if self._full_pdf_var.get() else "False"
        CONFIG['PDF_MAX_PAGES'] = str(pages)
        CONFIG['SKIP_EMPTY_ABS'] = "True" if self._skip_empty_var.get() else "False"
        
        CONFIG['USE_RECENT'] = "True" if self._use_recent_var.get() else "False"
        CONFIG['RECENT_DAYS'] = str(recent_days)
        
        CONFIG['FILENAME_FMT'] = self._filename_var.get()
        
        CONFIG['ADD_ZOTERO_NOTE'] = "True" if self._add_zotero_note_var.get() else "False"
        CONFIG['ZOTERO_API_KEY'] = self._zotero_key_var.get().strip()
        CONFIG['ZOTERO_USER_ID'] = self._zotero_uid_var.get().strip()
        
        if not save_config(CONFIG):
            return False
        self._last_saved = load_config()
        self._sync_globals_from_config()

        self.app._check_env()
        self.app._refresh_status_badges()
        
        if show_msg:
            self.destroy()
            messagebox.showinfo("Saved", "Preferences have been saved successfully.", parent=self.app.root)
        return True

    def _on_cancel(self):
        global CONFIG
        CONFIG = load_config()
        if CONFIG == self._last_saved:
            CONFIG = dict(self._initial_config)
            save_config(CONFIG)
        prompt_path = get_app_dir() / 'prompt_template.txt'
        if self._initial_prompt_exists and self._initial_prompt is not None:
            save_prompt_template(self._initial_prompt)
        elif not self._initial_prompt_exists and prompt_path.exists():
            try:
                prompt_path.unlink()
            except Exception:
                pass
        self._sync_globals_from_config()
        self.app._refresh_status_badges()
        self.grab_release()
        self.destroy()
        
    def _on_close(self):
        self.grab_release()
        self.destroy()
        
    def center_window(self):
        self.update_idletasks()
        w, h = 640, 700
        x = max(0, self.master.winfo_rootx() + (self.master.winfo_width() - w) // 2)
        y = max(0, self.master.winfo_rooty() + (self.master.winfo_height() - h) // 2)
        self.geometry(f"{w}x{h}+{x}+{y}")
        
    def _dialog_scroll(self, event):
        delta = event.delta
        if sys.platform != 'darwin':
            scroll_units = -1 * (delta // 120)
        else:
            # macOS trackpad/Magic Mouse triggers high frequency small deltas.
            # Scale down the delta by 3 to prevent rapid scrolling, maintaining direction.
            if delta > 0:
                scroll_units = -1 * max(1, delta // 3)
            elif delta < 0:
                scroll_units = -1 * min(-1, -(-delta // 3))
            else:
                scroll_units = 0
        self._canvas.yview_scroll(scroll_units, "units")

    def _bind_mousewheel(self, widget, callback):
        widget.bind("<MouseWheel>", callback)
        for child in widget.winfo_children():
            self._bind_mousewheel(child, callback)



# ─────────────────────────────────────────────
# Main App
# ─────────────────────────────────────────────
class ZOAApp:
    def __init__(self, root):
        self.root = root
        self.root.title("ZOA  ·  Zotero to Obsidian  ·  1.2.2")
        self.root.geometry(f"{min(1100, root.winfo_screenwidth()-50)}x{min(750, root.winfo_screenheight()-100)}")
        self.root.resizable(True, True)
        self.root.configure(bg=BG)
        self.root.minsize(850, 620)
        self.running = False
        self._build_ui()
        self._check_deps()
        self._check_env()
        self._refresh_status_badges()
        self._try_autoload_collections()

    def _build_ui(self):
        self._apply_combo_style()
        self.root.grid_columnconfigure(0, weight=1)
        self.root.grid_rowconfigure(1, weight=1)

        # ── Header
        header = tk.Frame(self.root, bg=BG_CARD, padx=22, pady=12)
        header.grid(row=0, column=0, sticky="ew")
        try:
            from PIL import Image, ImageTk
            with Image.open(get_resource_path("app_icon.ico")) as icon:
                self.brand = ImageTk.PhotoImage(icon.resize((32, 32), Image.Resampling.LANCZOS))
            tk.Label(header, image=self.brand, bg=BG_CARD).pack(side="left", padx=(0, 7))
        except (OSError, ImportError, AttributeError):
            pass
        tk.Label(header, text="ZOA", font=FONT_APPNAME, fg=FG, bg=BG_CARD).pack(side="left")
        tk.Frame(header, bg=BORDER_MID, width=1, height=18).pack(side="left", padx=14)
        tk.Label(header, text="Zotero to Obsidian", font=FONT_SMALL,
                 fg=FG_MID, bg=BG_CARD).pack(side="left")
        self.settings_btn = make_btn_ghost(header, "Settings", self._open_settings)
        self.settings_btn.pack(side="right")
        ModernButton(header, text="API usage", command=self._usage, bg=BG_CARD,
                     hover_bg=BG_HOVER, fg=FG_MID, font=FONT_SMALL, padx=12,
                     pady=7).pack(side="right", padx=8)

        # ── Scroll canvas: only the collection list and log scroll.
        self.main = tk.Frame(self.root, bg=BORDER)
        self.main.grid(row=1, column=0, sticky="nsew")
        self.main.grid_rowconfigure(0, weight=1)
        self.main.grid_columnconfigure(0, weight=1, minsize=275)
        self.main.grid_columnconfigure(1, weight=2, minsize=495)
        rail = tk.Frame(self.main, bg=BG, padx=18, pady=17)
        rail.grid(row=0, column=0, sticky="nsew", pady=1)
        rail.grid_propagate(False)
        work = tk.Frame(self.main, bg=BG_CARD, padx=24, pady=18)
        work.grid(row=0, column=1, sticky="nsew", padx=(1, 0), pady=1)
        work.grid_propagate(False)
        work.columnconfigure(0, weight=1)
        work.rowconfigure(6, weight=1)

        # ─── 01  Collections ──────────────────
        rail.grid_columnconfigure(0, weight=1)
        rail.grid_rowconfigure(2, weight=1)
        top = tk.Frame(rail, bg=BG)
        top.grid(row=0, column=0, sticky="ew")
        tk.Label(top, text="Zotero", font=FONT_LABEL_B,
                 fg=FG, bg=BG).pack(side="left")
        self._load_btn = ModernButton(top, "Refresh", self._load_collections, bg=BG,
                                      hover_bg=BG_HOVER, fg=ACCENT, font=FONT_SMALL, pady=4, padx=5)
        self._load_btn.pack(side="right")
        self.all_var = tk.BooleanVar()
        self.all_chk = ModernCheckbutton(rail, text="All libraries", variable=self.all_var,
                                         command=self._toggle_all, bg=BG, fg=FG_MID, font=FONT_SMALL)
        self.all_chk.grid(row=1, column=0, sticky="w", pady=(13, 12))
        ToolTip(self.all_chk, "Include all personal and group libraries, even unfiled items.")
        self._picker = CollectionPicker(rail)
        self._picker.grid(row=2, column=0, sticky="nsew")
        self.root.bind("<Control-f>", self._focus_search)
        self.root.bind("<Control-F>", self._focus_search)
        self._picker._search_entry.bind("<Escape>", lambda _: self._picker._search_var.set(""))

        # ── Active Configuration Bar
        title = tk.Frame(work, bg=BG_CARD)
        title.grid(row=0, column=0, sticky="ew")
        tk.Label(title, text="Paper summaries", font=FONT_H1,
                 fg=FG, bg=BG_CARD).pack(side="left")
        self.selection_label = tk.Label(title, text="No selection", font=FONT_SMALL,
                                        fg=FG_DIM, bg=BG_CARD)
        self.selection_label.pack(side="right")
        self._picker.bind("<<ScopeChanged>>", self._selection_changed)
        self.status_bar_f = self.badge_container = tk.Frame(work, bg=BG_CARD)
        self.badge_container.grid(row=1, column=0, sticky="ew", pady=(12, 16))
        self.badge_container.columnconfigure(1, weight=1)

        # ─── 02  Paths ────────────────────────
        paths = tk.Frame(work, bg=BG_CARD)
        paths.grid(row=2, column=0, sticky="ew")
        tk.Frame(paths, bg=BORDER, height=1).pack(fill="x", pady=(0, 12))
        self.pdf_path_var = tk.StringVar(value=PDF_PATH)
        self.obs_path_var = tk.StringVar(value=OBS_PATH)
        for label, variable, hint in [
            ("PDF folder", self.pdf_path_var, "Zotero storage or linked PDF folder"),
            ("Obsidian folder", self.obs_path_var, "Save Markdown notes in this folder"),
        ]:
            self._path_row(paths, variable, label, hint)

        # ─── 03  Progress ─────────────────────
        # ─── Run / Stop ───────────────────────
        actions = tk.Frame(work, bg=BG_CARD)
        actions.grid(row=3, column=0, sticky="ew", pady=(8, 16))
        self.run_btn = make_btn_primary(actions, "Run summary", self._start_run,
                                        bg_color=ACCENT_POINT, hover_color=ACCENT_POINT_H)
        self.run_btn.pack(side="right")
        self.stop_btn = make_btn_ghost(actions, "Stop", self._stop_run)
        self.stop_btn.pack(side="right", padx=10)
        self.stop_btn.config(state="disabled")
        self.prog_label = tk.Label(actions, text="Ready", font=FONT_SMALL, fg=FG_MID, bg=BG_CARD)
        self.prog_label.pack(side="left")
        self.prog_count = tk.Label(actions, text="", font=FONT_MONO, fg=FG_DIM, bg=BG_CARD)
        self.prog_count.pack(side="left", padx=10)
        sty = ttk.Style()
        sty.theme_use("default")
        sty.configure("Slim.Horizontal.TProgressbar", troughcolor=BORDER, background=ACCENT,
                      borderwidth=0, lightcolor=ACCENT, darkcolor=ACCENT, thickness=3)
        self.progress = ttk.Progressbar(work, style="Slim.Horizontal.TProgressbar",
                                        orient="horizontal", mode="determinate")
        self.progress.grid(row=4, column=0, sticky="ew")

        # Active processing details panel
        self.live_info_wrap = tk.Frame(work, bg=BG_CARD)
        self.live_info_wrap.grid(row=5, column=0, sticky="ew", pady=(15, 10))
        self.live_info_wrap.columnconfigure(0, weight=1)
        # Row 1: Active item title & author
        tk.Label(self.live_info_wrap, text="Activity", font=FONT_LABEL_B,
                 fg=FG, bg=BG_CARD).grid(row=0, column=0, sticky="w")
        self.stats_counter_lbl = tk.Label(self.live_info_wrap, text="0 saved    0 skipped",
                                          font=FONT_SMALL, fg=FG_DIM, bg=BG_CARD)
        self.stats_counter_lbl.grid(row=0, column=1, sticky="e")
        self.active_item_lbl = tk.Label(self.live_info_wrap, text="", font=FONT_SMALL,
                                        fg=FG, bg=BG_CARD, anchor="w", width=1)
        self.active_item_lbl.grid(row=1, column=0, columnspan=2, sticky="ew")
        # Row 2: Current stage / phase description and mini stats counter
        self.active_phase_lbl = tk.Label(self.live_info_wrap, text="", font=FONT_SMALL,
                                         fg=FG_MID, bg=BG_CARD, width=1, anchor="w")
        self.active_phase_lbl.grid(row=2, column=0, columnspan=2, sticky="ew")
        for label in (self.active_item_lbl, self.active_phase_lbl):
            label.grid_remove()
        self.item_tip = ToolTip(self.active_item_lbl, "")
        self.phase_tip = ToolTip(self.active_phase_lbl, "")

        # ─── 04  Log ──────────────────────────
        log_wrap = tk.Frame(work, bg=LOG_BG, highlightthickness=1, highlightbackground=BORDER)
        log_wrap.grid(row=6, column=0, sticky="nsew")
        vsb_log = ModernScrollbar(log_wrap, command=None, orient="vertical",
                                  thumb_color=BORDER_MID, hover_color=ACCENT,
                                  trough_color=LOG_BG, width=9)
        vsb_log.pack(side="right", fill="y")
        self.log_box = tk.Text(log_wrap, height=1, width=1, font=FONT_LOG, bg=LOG_BG, fg=LOG_FG,
                               insertbackground=LOG_FG, wrap="word", relief="flat", spacing3=3,
                               padx=13, pady=11, yscrollcommand=vsb_log.set, state="disabled")
        self.log_box.pack(side="left", fill="both", expand=True)
        vsb_log.command = self.log_box.yview
        for name, color in (("ok", LOG_OK), ("info", LOG_FG), ("warn", LOG_WARN),
                            ("err", "#AA3530"), ("done", LOG_OK), ("skip", LOG_SKIP)):
            self.log_box.tag_config(name, foreground=color)
        self.log_box.tag_config("time", foreground=FG_DIM, font=FONT_MONO)
        self.status_var = tk.StringVar(value="Select a library or folder to summarize.")
        footer = tk.Frame(self.root, bg=BG, padx=18, pady=6)
        footer.grid(row=2, column=0, sticky="ew")
        tk.Label(footer, text="ZOA 1.2.2    ·    © 2026 Heeyoung Lee    ·    CC BY-NC 4.0",
                 font=FONT_VER, fg=FG_DIM, bg=BG).pack(side="right", padx=(12, 0))
        tk.Label(footer, textvariable=self.status_var, font=FONT_SMALL,
                 fg=FG_MID, bg=BG, anchor="w").pack(side="left", fill="x", expand=True)

    def _selection_changed(self, event=None):
        count = len(self._picker.get_selected())
        scope = "All libraries" if self.all_var.get() else (
            "1 collection" if count == 1 else f"{count} collections"
        )
        libraries = len(self._picker.get_selected_libraries())
        if not self.all_var.get() and libraries:
            scope = "1 library" if libraries == 1 else f"{libraries} libraries"
            if count > libraries:
                scope += " + 1 folder" if count - libraries == 1 else f" + {count - libraries} folders"
        self.selection_label.config(text=scope if count or self.all_var.get() else "No selection")
        if not self.running:
            self.status_var.set("Ready to summarize." if count or self.all_var.get()
                                else "Select a library or folder to summarize.")

    def _focus_search(self, event=None):
        if not self._picker._is_disabled:
            self._picker._search_entry.focus_set()
            self._picker._search_entry.selection_range(0, "end")
        return "break"

    def stop_smooth_scroll(self):
        self._scrolling_active = False

    def _open_settings(self):
        CONFIG.update(load_config())
        dialog = SettingsDialog(self.root, self)
        self.root.wait_window(dialog)
        self._refresh_status_badges()

    def _on_root_scroll(self, event):
        if not hasattr(self, "_canvas"):
            return
        w = event.widget
        try:
            toplevel = w.winfo_toplevel()
            if toplevel != self.root:
                return
            cur = w
            while cur:
                if (cur is self._picker._canvas or 
                    cur is self._picker._inner or 
                    cur is self.log_box):
                    return
                cur = cur.master
        except: pass
        
        if not hasattr(self, "_target_scroll"):
            self._target_scroll = self._canvas.yview()[0]
            self._scrolling_active = False

        delta = event.delta
        bbox = self._canvas.bbox("all")
        if not bbox:
            return
        scroll_height = bbox[3] - bbox[1]
        view_height = self._canvas.winfo_height()
        if scroll_height <= view_height:
            return
            
        pixel_step = 80 if sys.platform != 'darwin' else 20
        multiplier = (delta / 120.0) if sys.platform != 'darwin' else (delta / 3.0)
        
        current_y = self._canvas.yview()[0]
        if not self._scrolling_active:
            self._target_scroll = current_y
            
        change_fraction = -(pixel_step * multiplier) / scroll_height
        self._target_scroll = max(0.0, min(1.0, self._target_scroll + change_fraction))
        
        if not self._scrolling_active:
            self._scrolling_active = True
            self._animate_scroll()

    def _animate_scroll(self):
        if not self._scrolling_active:
            return
        current_y = self._canvas.yview()[0]
        diff = self._target_scroll - current_y
        if abs(diff) < 0.001:
            self._canvas.yview_moveto(self._target_scroll)
            self._scrolling_active = False
            return
        step = current_y + diff * 0.2
        self._canvas.yview_moveto(step)
        self.root.after(12, self._animate_scroll)


    def _toggle_chk(self, parent, text, var, command=None, pad_left=0):
        chk = ModernCheckbutton(parent, text=text, variable=var,
                                command=command, bg=BG_CARD, fg=FG_MID, font=FONT_LABEL)
        chk.pack(side="left", padx=(pad_left, 0))

    def _path_row(self, parent, var, label="", hint=""):
        row = tk.Frame(parent, bg=BG_CARD)
        row.pack(fill="x", pady=5)
        field = tk.Label(row, text=label, width=15, font=FONT_SMALL,
                         anchor="w", fg=FG_MID, bg=BG_CARD)
        field.pack(side="left")
        ToolTip(field, hint)
        entry = make_entry(row, var, width=1)
        make_btn_ghost(row, "Browse…", lambda: self._browse(var)).pack(side="right")
        entry.pack(side="left", fill="x", expand=True, padx=(0, 8), ipady=8)
        entry.bind("<FocusOut>", lambda e: self._save_main_paths())
        entry.after_idle(lambda: entry.xview_moveto(1))

    def _apply_combo_style(self):
        s = ttk.Style()
        s.configure("TCombobox",
                    fieldbackground=BG_INPUT, background=BG_INPUT,
                    foreground=FG, selectbackground=BG_INPUT,
                    selectforeground=FG, bordercolor=BORDER,
                    arrowcolor=FG, relief="flat", padding=5)
        s.map("TCombobox",
              fieldbackground=[("readonly", BG_INPUT)],
              selectbackground=[("readonly", BG_INPUT)],
              selectforeground=[("readonly", FG)])

    def _browse(self, var):
        p = filedialog.askdirectory(initialdir=var.get() or os.path.expanduser("~"))
        if p:
            var.set(p)
            self._save_main_paths()

    def _save_main_paths(self):
        global CONFIG
        CONFIG.update(load_config())
        CONFIG['PDF_PATH'] = self.pdf_path_var.get().strip()
        CONFIG['OBS_PATH'] = self.obs_path_var.get().strip()
        save_config(CONFIG)

    def _toggle_all(self):
        self._picker.set_disabled(self.all_var.get())



    def _load_collections(self, silent=False):
        if not silent:
            self._log("Loading collections from local Zotero DB…", "info")
        self._load_btn.config(state="disabled")
        def _fetch():
            try:
                from contextlib import closing
                with closing(get_zotero_db()) as db:
                    entries = sqlite_get_navigation(db)
                self.root.after(0, lambda: self._set_collections(entries, silent=silent))
            except Exception as e:
                if not silent:
                    self.root.after(0, lambda err=e: self._log(f"Error: {err}", "err"))
            finally:
                self.root.after(0, lambda: self._load_btn.config(state="normal"))
        threading.Thread(target=_fetch, daemon=True).start()

    def _set_collections(self, entries, silent=False):
        self._picker.load(entries)
        count = sum(not isinstance(e, dict) or e.get("kind") != "library" for e in entries)
        if not silent:
            self._log(f"✓  {count} collections loaded.", "ok")
        else:
            self._log(f"Loaded {count} collections from Zotero.", "ok")

    def _try_autoload_collections(self):
        try:
            db_path = ZOTERO_DB or str(Path.home() / 'Zotero' / 'zotero.sqlite')
            if os.path.exists(db_path):
                self._load_collections(silent=True)
        except Exception:
            pass

    def _refresh_status_badges(self):
        try:
            for w in self.badge_container.winfo_children():
                w.destroy()

            cfg = load_config()
            prov = cfg.get('API_PROVIDER', 'gemini')
            model, _ = resolve_model_name(cfg.get('MODEL_NAME'), PROVIDER_NAMES.get(prov))
            full_pdf = cfg.get('FULL_PDF', 'True') == 'True'
            dup_mode = cfg.get('DUP_MODE', 'skip').capitalize()
            wiki = cfg.get('USE_WIKILINKS', 'True') == 'True'
            zot_note = cfg.get('ADD_ZOTERO_NOTE', 'False') == 'True'

            prov_display = {
                'gemini': 'Google Gemini',
                'claude': 'Anthropic Claude',
                'openai': 'OpenAI',
                'deepseek': 'DeepSeek'
            }.get(prov.lower(), prov.title())

            options = [
                ("Model", f"{prov_display}   /   {model}"),
                ("Input", ("Full PDF" if full_pdf else "Abstract only") + "    ·    " +
                 {"Skip": "Skip existing notes", "Overwrite": "Overwrite existing notes",
                  "Append": "Append to existing notes"}.get(dup_mode, dup_mode)),
                ("Output", "Obsidian" + (" with WikiLinks" if wiki else "") +
                 ("    +    Zotero notes" if zot_note else "")),
            ]
            for i, (name, value) in enumerate(options):
                tk.Label(self.badge_container, text=name, font=FONT_SMALL, fg=FG_DIM,
                         bg=BG_CARD, anchor="w", width=15).grid(row=i, column=0, sticky="w", pady=3)
                label = tk.Label(self.badge_container, text=value, font=FONT_SMALL, fg=FG,
                                 bg=BG_CARD, anchor="w", width=1)
                label.grid(row=i, column=1, sticky="ew")
                ToolTip(label, value)
        except Exception:
            pass

    def _update_active_info(self, item_text, phase_text, saved=None, skipped=None, total=None, failed=None):
        try:
            self.active_item_lbl.grid()
            self.active_phase_lbl.grid()
            self.item_tip.text = item_text
            self.phase_tip.text = phase_text
            self.active_item_lbl.config(text=item_text)
            self.active_phase_lbl.config(text=phase_text)
            if saved is not None and skipped is not None and total is not None:
                fail_n = failed or 0
                remaining = max(0, total - (saved + skipped + fail_n))
                fail_txt = f"  |  Failed: {fail_n}" if fail_n > 0 else ""
                self.stats_counter_lbl.config(
                    text=f"Saved: {saved}  |  Skipped: {skipped}{fail_txt}  |  Remaining: {remaining}"
                )
            elif saved is not None and skipped is not None:
                fail_txt = f"  |  Failed: {failed}" if failed else ""
                self.stats_counter_lbl.config(text=f"Saved: {saved}  |  Skipped: {skipped}{fail_txt}")
        except Exception:
            pass

    def _update_stats(self, saved, skipped, total, failed=0):
        try:
            remaining = max(0, total - (saved + skipped + failed))
            fail_txt = f"  |  Failed: {failed}" if failed > 0 else ""
            self.stats_counter_lbl.config(
                text=f"Saved: {saved}  |  Skipped: {skipped}{fail_txt}  |  Remaining: {remaining}"
            )
        except Exception:
            pass

    def _check_env(self):
        env_path = get_app_dir() / '.env'
        if env_path.exists():
            self._log("Settings loaded from .env", "ok")
        else:
            self._log("  .env not found — run Setup to configure.", "warn")

    def _check_deps(self):
        missing = check_and_import()
        if missing:
            self._log("Missing packages: " + ", ".join(missing), "err")
            self._log("Run:  pip install " + " ".join(missing), "err")

    def _log(self, msg, tag="info"):
        if threading.current_thread() is not threading.main_thread():
            try:
                self.root.after(0, lambda m=msg, t=tag: self._log(m, t))
            except tk.TclError:
                pass
            return
        try:
            self.log_box.config(state="normal")
            for line in msg.splitlines():
                line = line.strip()
                if not line or not line.strip("─="):
                    continue
                self.log_box.insert("end", datetime.now().strftime("%H:%M:%S   "), "time")
                self.log_box.insert("end", line.lstrip("✓✗⚠•ℹ  ") + "\n", tag)
            self.log_box.see("end")
            self.log_box.config(state="disabled")
        except tk.TclError:
            pass

    def _set_status(self, msg):
        if threading.current_thread() is not threading.main_thread():
            try:
                self.root.after(0, lambda m=msg: self._set_status(m))
            except tk.TclError:
                pass
            return
        try:
            self.status_var.set(msg)
        except tk.TclError:
            pass

    def _set_progress(self, current, total):
        try:
            pct = int(current / total * 100) if total > 0 else 0
            self.progress['value'] = pct
            self.prog_count.config(text=f"{current} / {total}")
            self.prog_label.config(text=f"{pct}%  complete")
        except tk.TclError:
            pass

    def _usage(self):
        try:
            cfg = load_config()
            provider, name, _ = provider_credentials(cfg)
            model, _ = resolve_model_name(cfg.get("MODEL_NAME"), name)
            if any(model in models for other, models in PROVIDER_MODELS.items() if other!=name):
                raise ValueError("Model belongs to another provider. Check Settings.")
            zoa_usage.show_usage(self.root, zoa_usage.Meter(get_app_dir(), provider, model))
        except (ValueError, OSError, sqlite3.Error) as exc:
            messagebox.showerror("API usage", str(exc))

    def _start_run(self):
        if check_and_import():
            self._log("Install missing packages first.", "err"); return
        use_all   = self.all_var.get()
        col_names = [] if use_all else self._picker.get_selected()
        col_ids = None if use_all else self._picker.get_selected_ids()
        library_ids = None if use_all else self._picker.get_selected_libraries()
        if not use_all and not col_names:
            self._log("Select a library or folder first.", "err")
            return
        pdf_path    = self.pdf_path_var.get().strip()
        obs_path    = self.obs_path_var.get().strip()
        
        # Auto-save paths to CONFIG
        global CONFIG
        CONFIG.update(load_config())
        CONFIG['PDF_PATH'] = pdf_path
        CONFIG['OBS_PATH'] = obs_path
        if not save_config(CONFIG):
            return

        # Load settings from CONFIG
        read_full     = CONFIG.get('FULL_PDF', 'True') == 'True'
        try:
            limit = int(CONFIG.get('LIMIT', '500'))
        except:
            limit = 500
        try:
            keyword_count = int(CONFIG.get('KEYWORD_COUNT', '5'))
        except:
            keyword_count = 5
            
        dup_mode      = CONFIG.get('DUP_MODE', 'skip')
        use_wiki      = CONFIG.get('USE_WIKILINKS', 'True') == 'True'
        use_recent    = CONFIG.get('USE_RECENT', 'False') == 'True'
        try:
            recent_days = int(CONFIG.get('RECENT_DAYS', '7')) if use_recent else None
        except:
            recent_days = 7 if use_recent else None
            
        if not obs_path:
            self._log("Set Obsidian output folder first.", "err"); return

        self.running = True
        self.run_btn.config(state="disabled")
        self.stop_btn.config(state="normal", fg=FG)
        self._set_status("Running…")
        self._update_active_info("Initializing…", "Connecting to database and verifying paths…", 0, 0, 0, 0)
        self.progress['value'] = 0
        self.prog_label.config(text="Starting…")
        self.prog_count.config(text="")
        self.log_box.config(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.config(state="disabled")

        # Freeze the provider and credentials together before starting the worker.
        run_config = CONFIG.copy()
        threading.Thread(
            target=self._run_pipeline,
            args=(col_names, pdf_path, obs_path, read_full,
                  limit, run_config, dup_mode, use_wiki,
                  use_recent, recent_days, keyword_count, col_ids, library_ids),
            daemon=True).start()

    def _stop_run(self):
        self.running = False
        self._set_status("Stopping…")
        self._log("Stop requested.", "warn")
        self.root.after(0, lambda: self.active_phase_lbl.config(text="Stop requested by user. Finishing current operation…"))

    def _run_pipeline(self, col_names, pdf_path, obs_path, read_full,
                      limit, run_config, dup_mode, use_wiki, use_recent, recent_days, keyword_count=5, col_ids=None, library_ids=None):
        db = meter = None
        try:
            _cfg = run_config
            active_provider, prov_name, active_key = provider_credentials(_cfg)
            active_model = _cfg.get('MODEL_NAME') or PROVIDER_DEFAULT_MODELS[prov_name]
            active_model, dep_notice = resolve_model_name(active_model, prov_name)
            if any(active_model in models for name, models in PROVIDER_MODELS.items()
                   if name != prov_name):
                raise ValueError("Model belongs to another provider. Check Settings.")
            meter = zoa_usage.Meter(get_app_dir(), active_provider, active_model)
            self._log("API prices and budget available in API usage." if not meter.rates else
                      f"Per-run USD budget: {meter.rates[2] or 'off'} (estimate)", "info")
            if dup_mode not in ("skip", "overwrite", "update", "merge"):
                raise ValueError("Invalid duplicate mode. Check Settings.")
            if not active_key:
                self._log(f"Error: API Key for {prov_name} is missing in your .env configuration.", "err")
                return

            if dep_notice:
                self._log(f"⚠  {dep_notice}", "warn")

            self._log(f"Connecting to {prov_name} API…", "info")
            self._log(f"✓  {prov_name} (using {active_model}) initialized.", "ok")

            add_zotero_note = _cfg.get('ADD_ZOTERO_NOTE', 'False') == 'True'
            zotero_api_key  = _cfg.get('ZOTERO_API_KEY', '').strip()
            zotero_user_id  = _cfg.get('ZOTERO_USER_ID', '').strip()
            if add_zotero_note:
                if not zotero_api_key:
                    self._log("⚠  Zotero note sync enabled, but ZOTERO_API_KEY is not set in Settings.", "warn")
                else:
                    self._log("✓  Zotero child note sync enabled (Web API).", "ok")
                    self._log("   (Notes upload to Zotero Cloud; sync Zotero or restart to view locally)", "info")

            self._log("Opening local Zotero database…", "info")
            db_path = _cfg.get("ZOTERO_DB") or str(Path.home() / "Zotero" / "zotero.sqlite")
            db = get_zotero_db(db_path)
            self._log("✓  Zotero DB connected.", "ok")

            pdf_index = []
            if read_full and pdf_path and os.path.exists(pdf_path):
                self._log("Indexing PDFs…", "info")
                pdf_index = index_pdf_files(pdf_path)
                self._log(f"✓  {len(pdf_index)} PDFs indexed.", "ok")
            elif read_full:
                self._log("No extra PDF folder. Checking registered Zotero attachments.", "info")

            self._log("Fetching items from Zotero DB…", "info")
            db.execute("BEGIN")
            if not col_names and col_ids is None and library_ids is None:
                self._log("  Mode: All libraries", "info")
                row_items = sqlite_get_items(db, col_ids=None, limit=-1 if use_recent else limit)
            else:
                self._log(f"  Mode: Collections — {col_names}", "info")
                all_col_ids = []
                if col_ids or library_ids:
                    for cid in col_ids or ():
                        ids = sqlite_get_collection_tree_ids(db, cid)
                        all_col_ids.extend(ids)
                    all_col_ids = list(dict.fromkeys(all_col_ids))
                    self._log(f"  Selected {len(library_ids or [])} libraries and {len(col_ids or [])} folders "
                              f"({len(all_col_ids)} folders including subcollections)", "info")
                else:
                    for col_name in col_names:
                        ids = sqlite_get_collection_ids(db, col_name)
                        self._log(f"  '{col_name}' → {len(ids)} collection(s)", "info")
                        all_col_ids.extend(ids)
                    all_col_ids = list(dict.fromkeys(all_col_ids))
                row_items = sqlite_get_items(db, col_ids=all_col_ids, library_ids=library_ids,
                                             limit=-1 if use_recent else limit)

            if use_recent and recent_days:
                cutoff = datetime.now(timezone.utc) - timedelta(days=recent_days)
                before = len(row_items)
                row_items = [
                    it for it in row_items
                    if max(
                        self._parse_date(it.get('dateAdded', '')),
                        self._parse_date(it.get('dateModified', '')),
                    ) >= cutoff
                ]
                row_items = row_items[:limit] if limit>0 else row_items
                self._log(f"  Recent filter ({recent_days}d): {before} → {len(row_items)}", "ok")

            # Snapshot the selected items in one short read transaction.
            prepared = []
            for row in row_items:
                if not self.running:
                    break
                iid = row["itemID"]
                scope = db.execute(
                    "SELECT g.groupID FROM items i LEFT JOIN groups g ON g.libraryID=i.libraryID "
                    "WHERE i.itemID=? AND i.key=?", (iid, row["key"])
                ).fetchone()
                if scope is None:
                    continue
                row["group"] = scope[0]
                row["metadata"] = (sqlite_get_item_data(db, iid), sqlite_get_creators(db, iid), sqlite_get_tags(db, iid))
                if read_full:
                    row["pdf"] = sqlite_get_attachment_pdf(db, iid, pdf_path, db_path)
                    row["registered"] = bool(db.execute(
                        """SELECT 1 FROM itemAttachments WHERE parentItemID=? AND linkMode IN (0,1,2)
                           AND itemID NOT IN (SELECT itemID FROM deletedItems)
                           AND (contentType='application/pdf' OR lower(path) LIKE '%.pdf') LIMIT 1""",
                        (iid,)
                    ).fetchone())
                prepared.append(row)
            db.close()
            db = None
            row_items = prepared
            total = len(row_items)
            self._log(f"✓  {total} items to process.\n" + "─" * 50, "ok")
            self.root.after(0, lambda: self._set_progress(0, total))
            self.root.after(0, lambda t=total: self._update_active_info(
                f"Starting pipeline ({t} items)…",
                "Initializing document scanner and checking output directories…",
                0, 0, t, 0
            ))
            if not os.path.exists(obs_path): os.makedirs(obs_path)
            success = skip_count = fail_count = uploaded = upload_errors = 0

            use_custom_prompt = _cfg.get('CUSTOM_PROMPT', 'False') == 'True'
            raw_template = load_prompt_template() if use_custom_prompt else DEFAULT_PROMPT_TEMPLATE

            for idx, row in enumerate(row_items, 1):
                if not self.running: break
                item_id       = row['itemID']
                item_key      = row['key']
                date_added    = row.get('dateAdded') or ''
                date_modified = row.get('dateModified') or ''

                fields, creators_raw, zot_tags = row["metadata"]

                title       = fields.get('title', 'No Title')
                raw_abstract = fields.get('abstractNote')
                abstract    = str(raw_abstract).strip() if raw_abstract is not None else ''
                date        = clean_date(fields.get('date', 'No Date'))
                url         = fields.get('url', '')
                publication = fields.get('publicationTitle', 'No Journal')

                all_authors, author_for_file = [], "Unknown"
                if creators_raw:
                    for c in creators_raw:
                        name = f"{c['lastName']}, {c['firstName']}".strip(", ") if c['lastName'] else c['firstName']
                        if name: all_authors.append(name)
                    first = creators_raw[0]['lastName'] or creators_raw[0]['firstName'] or 'Unknown'
                    if len(creators_raw) == 1:
                        author_for_file = first
                    elif len(creators_raw) == 2:
                        second = creators_raw[1]['lastName'] or creators_raw[1]['firstName'] or 'Unknown'
                        author_for_file = f"{first} and {second}"
                    else:
                        author_for_file = f"{first} et al"

                year_m = re.search(r'\d{4}', date)
                year   = year_m.group(0) if year_m else 'NoYear'
                
                # Dynamic filename formatting based on preferences
                fmt = _cfg.get('FILENAME_FMT', 'default')
                if fmt == 'title':
                    filename = clean_filename(f"{title}.md")
                elif fmt == 'year_author_title':
                    filename = clean_filename(f"[{year}] {author_for_file} - {title}.md")
                elif fmt == 'author_year_title':
                    filename = clean_filename(f"{author_for_file} ({year}) - {title}.md")
                else:
                    # 'default'
                    pub_ac = ("".join(w[0] for w in publication.split()).upper()
                              if publication and publication != 'No Journal' else "NoJournal")
                    filename = clean_filename(f"{author_for_file}_{year}_{pub_ac}.md")
                group = row["group"]
                zotero_link = (f"zotero://select/groups/{group}/items/{item_key}" if group
                               else f"zotero://select/items/0_{item_key}")
                try:
                    full_path, original = note_destination(obs_path, filename, zotero_link, item_key)
                    filename = full_path.name
                except OSError as exc:
                    self._log(f"Note unavailable: {filename} ({exc})", "err")
                    fail_count += 1
                    self.root.after(0, lambda i=idx, s=success, k=skip_count, f=fail_count, t=total: (
                        self._set_progress(i, t), self._update_stats(s, k, t, f)
                    ))
                    continue
                pg          = f"[{idx:>3}/{total}]"

                title_clean = (title[:55] + "…") if len(title) > 58 else title
                item_display = f"{author_for_file} ({year}) — \"{title_clean}\""
                self.root.after(0, lambda d=item_display, i=idx, t=total, s=success, k=skip_count, f=fail_count:
                    self._update_active_info(f"[{i}/{t}] {d}", "Scanning local storage for PDF…", s, k, t, f))

                # Check for empty abstract skip setting
                if _cfg.get('SKIP_EMPTY_ABS', 'False') == 'True' and not abstract.strip():
                    self._log(f"{pg}  skip (empty abstract)  {title}", "skip")
                    skip_count += 1
                    self.root.after(0, lambda i=idx, s=success, k=skip_count, f=fail_count, t=total: (
                        self._set_progress(i, t),
                        self._update_stats(s, k, t, f)
                    ))
                    continue

                if original is not None:
                    if dup_mode == "skip":
                        self._log(f"{pg}  skip  {filename}", "skip")
                        skip_count += 1
                        self.root.after(0, lambda i=idx, s=success, k=skip_count, f=fail_count, t=total: (
                            self._set_progress(i, t),
                            self._update_stats(s, k, t, f)
                        ))
                        continue
                    elif dup_mode == "update":
                        try:
                            mtime = datetime.fromtimestamp(os.path.getmtime(full_path), tz=timezone.utc)
                        except OSError:
                            self._log("File changed. Rescan needed.", "warn")
                            fail_count += 1
                            continue
                        item_ts = max(self._parse_date(date_added), self._parse_date(date_modified))
                        if item_ts <= mtime:
                            self._log(f"{pg}  up-to-date  {filename}", "skip")
                            skip_count += 1
                            self.root.after(0, lambda i=idx, s=success, k=skip_count, f=fail_count, t=total: (
                                self._set_progress(i, t),
                                self._update_stats(s, k, t, f)
                            ))
                            continue
                        else:
                            self._log(f"{pg}  updating  {filename}", "warn")
                    elif dup_mode == "merge":
                        self._log(f"{pg}  merge  {filename}", "info")

                self._log(f"{pg}  →  {filename}", "info")
                self._set_status(f"{pg} Processing…")

                has_pdf = False; content_source = "abstract"; final_text = abstract
                pdf_detail = "Abstract"
                if read_full:
                    matched = row["pdf"]
                    if not matched and pdf_index and not row["registered"]:
                        matched = find_best_pdf_match(fields, creators_raw, pdf_index)
                    if matched:
                        try:
                            fn_base = os.path.basename(matched)
                            self.root.after(0, lambda d=item_display, i=idx, t=total, fn=fn_base, s=success, k=skip_count, f=fail_count:
                                self._update_active_info(f"[{i}/{t}] {d}", f"Extracting PDF text from {fn}…", s, k, t, f))
                            from pypdf import PdfReader
                            if not available_pdf(matched):
                                raise ValueError("PDF unavailable or over 80 MB.")
                            try:
                                max_pages = max(1, int(_cfg.get('PDF_MAX_PAGES', '30')))
                            except ValueError:
                                max_pages = 30
                            with open(matched,"rb") as stream:
                                reader = PdfReader(stream)
                                page_count = len(reader.pages)
                                pages = [p.extract_text() or "" for p in reader.pages[:max_pages]]
                            extracted = "\n\n".join(pages)
                            if sum(c.isalnum() for c in extracted) > 500 and len(set(extracted.split())) > 15:
                                partial = (page_count > max_pages or len(extracted)>50000
                                           or any(len(text.strip())<60 for text in pages))
                                content_source = "partial PDF, omitted pages or text" if partial else "full PDF content"
                                if partial:
                                    self._log("       Partial PDF. Some pages or text omitted.", "warn")
                                final_text = extracted
                                has_pdf = True
                                pdf_detail = f"{fn_base} · {len(pages)}/{page_count} pages read · {min(50000,len(extracted))} characters sent"
                                self._log(f"       ✓  {os.path.basename(matched)}", "ok")
                            else:
                                self._log("       —  PDF insufficient; using abstract.", "warn")
                        except Exception as e:
                            self._log(f"       ✗  PDF error: {e}", "warn")
                    else:
                        self._log("       —  No unambiguous PDF match. Trying abstract.", "warn")

                if not final_text or not final_text.strip():
                    self._log("       ✗  No abstract or PDF text content. Skipping.", "warn")
                    skip_count += 1
                    self.root.after(0, lambda i=idx, s=success, k=skip_count, f=fail_count, t=total: (
                        self._set_progress(i, t),
                        self._update_stats(s, k, t, f)
                    ))
                    continue

                try:
                    prompt = raw_template.format(
                        content_source=content_source,
                        title=title,
                        keyword_count=keyword_count,
                        text=final_text[:50000]
                    )
                except Exception as format_err:
                    self._log(f"       ⚠  Prompt format error: {format_err}. Using fallback.", "warn")
                    prompt = DEFAULT_PROMPT_TEMPLATE.format(
                        content_source=content_source,
                        title=title,
                        keyword_count=keyword_count,
                        text=final_text[:50000]
                    )
                self.root.after(0, lambda d=item_display, i=idx, t=total, p=prov_name, m=active_model, s=success, k=skip_count, f=fail_count:
                    self._update_active_info(f"[{i}/{t}] {d}", f"Generating AI summary via {p} ({m})…", s, k, t, f))
                summary_text = None
                summary_err = None
                for attempt in range(2):
                    if not self.running:
                        break
                    meter.check(prompt)
                    usage = {}
                    status = "error"
                    try:
                        if active_provider == 'gemini':
                            summary_text = call_gemini_api(active_key, active_model, prompt, usage=usage)
                        elif active_provider == 'claude':
                            summary_text = call_claude_api(active_key, active_model, prompt, usage=usage)
                        elif active_provider in ('openai', 'deepseek'):
                            url = f"https://api.{active_provider}.com/v1/chat/completions"
                            summary_text = call_openai_compatible_api(url, active_key, active_model, prompt, usage=usage)
                        status = "ok"
                        break
                    except Exception as e:
                        summary_err = e
                        if isinstance(e, ModelRequestError) and e.code in (400,401,403,404,413,422,429):
                            status = "rejected"
                        elif meter.rates and meter.rates[2]:
                            # An ambiguous request may still have incurred a charge.
                            break
                        if not (isinstance(e, (TimeoutError, urllib.error.URLError)) or
                                isinstance(e, ModelRequestError) and e.retryable):
                            break
                    finally:
                        meter.record(usage, status)
                        usage.clear()
                        self._log(meter.summary(), "info")
                    if attempt == 0 and self.running:
                        self._log(f"       ⚠  Error: {summary_err}. Retrying in 5s…", "warn")
                        time.sleep(5)

                if not self.running:
                    break
                if not summary_text:
                    self._log(f"       ✗  Summary failed: {summary_err}", "err")
                    fail_count += 1
                    self.root.after(0, lambda i=idx, s=success, k=skip_count, f=fail_count, t=total: (
                        self._set_progress(i, t),
                        self._update_stats(s, k, t, f)
                    ))
                    continue

                if use_wiki:
                    kws          = extract_keywords_from_summary(summary_text)
                    summary_text = apply_wikilinks_to_summary(summary_text, kws)
                    authors_wl   = to_wikilinks(all_authors)
                    journal_wl   = f"[[{publication.title()}]]" if publication else "No Journal"
                    tags_wl      = to_wikilinks(zot_tags) if zot_tags else "None"
                else:
                    authors_wl = ", ".join(all_authors)
                    journal_wl = publication.title() if publication else "No Journal"
                    tags_wl    = ", ".join(zot_tags) if zot_tags else "None"

                authors_yaml = "\n".join(f'  - "{sanitize_yaml(a)}"' for a in all_authors)
                md_content = f"""---
title: "{sanitize_yaml(title)}"
authors:
{authors_yaml}
date: "{sanitize_yaml(date)}"
date_added: "{sanitize_yaml(date_added)}"
journal: "{sanitize_yaml(publication.title() if publication else 'No Journal')}"
url: "{sanitize_yaml(url)}"
zotero_link: "{zotero_link}"
---

# {" ".join(title.split())}

## Bibliographic Info
- **Authors**: {authors_wl}
- **Journal**: {journal_wl}
- **Date**: {date}
- **Zotero Link**: [Open in Zotero]({zotero_link})
- **PDF Status**: {"PDF Found" if has_pdf else "Abstract used"}
- **Source**: {pdf_detail}
- **Model**: {active_model}
- **Zotero Tags**: {tags_wl}
- **URL**: {url}

## AI Summary ({content_source})
{summary_text}

---
## Original Abstract
{sanitize_abstract(abstract)}
"""
                self.root.after(0, lambda d=item_display, i=idx, t=total, s=success, k=skip_count, f=fail_count:
                    self._update_active_info(f"[{i}/{t}] {d}", "Saving note to Obsidian vault…", s, k, t, f))
                if not self.running:
                    break
                output = md_content.encode("utf-8")
                if dup_mode == "merge" and original and original.strip():
                    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M")
                    merged_section = (
                        f"\n\n---\n\n"
                        f"## AI Summary ({content_source}) — Updated {timestamp} ({active_model})\n"
                        f"{summary_text}\n"
                    )
                    output = original + merged_section.encode("utf-8")
                try:
                    atomic_write(full_path, output, protect=True, expected=original)
                except OSError as exc:
                    self._log(f"Save failed: {filename} ({exc})", "err")
                    fail_count += 1
                    self.root.after(0, lambda i=idx, s=success, k=skip_count, f=fail_count, t=total: (
                        self._set_progress(i, t), self._update_stats(s, k, t, f)
                    ))
                    continue
                self._log("       ✓  Saved.", "ok")

                if add_zotero_note and zotero_api_key and group:
                    self._log("Group item: personal Zotero upload skipped.", "warn")
                if self.running and add_zotero_note and zotero_api_key and item_key and not group:
                    self.root.after(0, lambda d=item_display, i=idx, t=total, s=success, k=skip_count, f=fail_count:
                        self._update_active_info(f"[{i}/{t}] {d}", "Syncing child note via Zotero Web API…", s, k, t, f))
                    clean_summary = re.sub(r'\[\[(.*?)\]\]', r'\1', summary_text)
                    note_body = markdown_to_zotero_html(clean_summary)
                    note_html = f"<h2>AI Summary ({content_source})</h2>\n" + note_body
                    ok, msg = call_zotero_add_note(zotero_api_key, zotero_user_id, item_key, note_html)
                    if ok:
                        uploaded += int(msg == "Success")
                        self._log("       ✓  " + ("Zotero child note added." if msg == "Success" else msg), "ok")
                    else:
                        upload_errors += 1
                        self._log(f"       ⚠  Zotero note error: {msg}", "warn")

                success += 1
                self.root.after(0, lambda i=idx, s=success, k=skip_count, f=fail_count, t=total: (
                    self._set_progress(i, t),
                    self._update_stats(s, k, t, f)
                ))
                time.sleep(1)

            stopped = not self.running
            processed = success + skip_count + fail_count
            self._log("\n" + "─" * 50, "warn" if stopped else "ok")
            fail_log = f"  |  {fail_count} failed" if fail_count > 0 else ""
            if stopped:
                self._log(f"Stopped by user.  {success} saved  |  {skip_count} skipped{fail_log}.", "warn")
            else:
                self._log(f"Done.  {success} saved  |  {skip_count} skipped{fail_log}.", "done")
            if upload_errors:
                self._log(f"Zotero uploads failed: {upload_errors}. Local notes kept. Skip does not retry uploads.", "warn")
            if uploaded > 0:
                self._log("ℹ  Zotero Note Sync Notice:", "ok")
                self._log(f"   • {uploaded} new summaries uploaded to Zotero Cloud.", "info")
                self._log("   • In Zotero Desktop, press Ctrl+Shift+S (or click the green Sync icon) to view them.", "info")
                self._log("   • If sync takes long or notes do not appear immediately, please restart Zotero.", "warn")
            fail_stat = f", {fail_count} failed" if fail_count > 0 else ""
            if stopped:
                self._set_status(f"Stopped — {success} saved, {skip_count} skipped{fail_stat}.")
                self.root.after(0, lambda p=processed, t=total: self._set_progress(p, t))
                phase_msg = f"Stopped after {processed}/{total}: {success} saved, {skip_count} skipped{fail_stat}."
                self.root.after(0, lambda s=success, k=skip_count, f=fail_count, t=total, m=phase_msg:
                    self._update_active_info("Processing Stopped", m, s, k, t, f))
            else:
                self._set_status(f"Done — {success} processed, {skip_count} skipped{fail_stat}.")
                self.root.after(0, lambda: self._set_progress(total, total))
                phase_msg = (
                    f"Completed: {success} saved. Sync Zotero (Ctrl+Shift+S) or restart Zotero if slow."
                    if (uploaded > 0)
                    else f"Completed: {success} saved, {skip_count} skipped{fail_stat}."
                )
                self.root.after(0, lambda s=success, k=skip_count, f=fail_count, t=total, m=phase_msg:
                    self._update_active_info("Processing Complete", m, s, k, t, f))

        except zoa_usage.BudgetStop as exc:
            self._log(str(exc), "warn")
            detail = f"{success} saved, {skip_count} skipped, {fail_count} failed, {uploaded} uploaded, {upload_errors} upload errors."
            self._log(detail, "warn")
            if uploaded:
                self._log("Sync Zotero to see the new child notes.", "info")
            self._set_status("Stopped by API budget check.")
            self.root.after(0,lambda: self._update_active_info("Budget stop",detail,success,skip_count,total,fail_count))
        except Exception as e:
            import traceback
            self._log(f"Fatal: {e}", "err")
            self._log(traceback.format_exc(), "err")
            self._set_status("Error.")
        finally:
            try:
                if db is not None:
                    db.close()
            except:
                pass
            self._finish()

    def _parse_date(self, s):
        if not s:
            return datetime.min.replace(tzinfo=timezone.utc)
        try:
            dt = datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
        s_clean = re.sub(r'[+-]\d{2}:?\d{2}$', '', str(s).strip()).rstrip('Z').split('.', 1)[0]
        for fmt, length in (("%Y-%m-%d %H:%M:%S", 19), ("%Y-%m-%dT%H:%M:%S", 19), ("%Y-%m-%d", 10)):
            try:
                return datetime.strptime(s_clean[:length], fmt).replace(tzinfo=timezone.utc)
            except Exception:
                continue
        return datetime.min.replace(tzinfo=timezone.utc)

    def _finish(self):
        self.running = False
        try:
            self.root.after(0, lambda: self.run_btn.config(state="normal"))
            self.root.after(0, lambda: self.stop_btn.config(state="disabled"))
        except tk.TclError:
            pass


# ─────────────────────────────────────────────
# First-run Setup Wizard
# ─────────────────────────────────────────────
class SetupWizard(tk.Toplevel):
    """Modal setup wizard shown on first launch (no .env or missing API keys)."""

    STEPS = [
        {
            "title": "API Keys",
            "icon": "🔑",
            "desc": ("Enter the API keys for the services you want to use.\n"
                     "You need at least one key configured to run the application."),
            "type": "keys",
        },
        {
            "title": "Default Provider",
            "icon": "🤖",
            "desc": "Select which AI provider you want to use by default.",
            "type": "provider",
        },
        {
            "title": "Obsidian Vault Folder",
            "icon": "📓",
            "desc": ("Choose the Obsidian folder where summary notes will be saved.\n"
                     "You can also set or change this later inside the app."),
            "field": "OBS_PATH",
            "label": "Obsidian Output Folder",
            "placeholder": "C:\\Users\\You\\Obsidian\\Papers",
            "browse": True,
            "required": False,
        },
        {
            "title": "Zotero Database",
            "icon": "📚",
            "desc": ("ZOA reads your local Zotero database directly — "
                     "no sync needed.\nLeave blank to use the default Zotero location."),
            "field": "ZOTERO_DB",
            "label": "Zotero DB Path  (zotero.sqlite)",
            "placeholder": "Auto-detect  (leave blank for default)",
            "browse": "file",
            "required": False,
        },
        {
            "title": "PDF Folder",
            "icon": "📄",
            "desc": ("Optional: point to the folder where Zotero stores PDFs\n"
                     "to enable full-text summarization instead of abstract-only."),
            "field": "PDF_PATH",
            "label": "Zotero PDF Storage Folder",
            "placeholder": "Optional — leave blank to use abstract only",
            "browse": True,
            "required": False,
        },
    ]

    def __init__(self, parent, is_initial: bool = True):
        super().__init__(parent)
        self._is_initial = is_initial
        self.title("Setup — ZOA (Zotero-Obsidian-AI Summary)")
        self.geometry("560x640")
        apply_window_icon(self)

        self.resizable(False, False)
        self.configure(bg=BG)
        self.grab_set()                 # modal
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._step   = 0
        self._values = {
            "GEMINI_KEY": tk.StringVar(),
            "CLAUDE_KEY": tk.StringVar(),
            "OPENAI_KEY": tk.StringVar(),
            "DEEPSEEK_KEY": tk.StringVar(),
            "OBS_PATH": tk.StringVar(),
            "ZOTERO_DB": tk.StringVar(),
            "PDF_PATH": tk.StringVar(),
        }
        self._provider_var = tk.StringVar(value="gemini")
        self._ok     = False            # did the user finish setup?

        # Normal python dictionary to safely keep track of values across screens.
        # This prevents values from getting lost when Tkinter destroys entry widgets.
        self._saved_data = {
            "GEMINI_KEY": "",
            "CLAUDE_KEY": "",
            "OPENAI_KEY": "",
            "DEEPSEEK_KEY": "",
            "OBS_PATH": "",
            "ZOTERO_DB": "",
            "PDF_PATH": "",
            "API_PROVIDER": "gemini",
        }

        # pre-fill with existing config
        cfg = load_config()
        for field in self._values:
            val = cfg.get(field, "")
            self._values[field].set(val)
            self._saved_data[field] = val
        if cfg.get("API_PROVIDER"):
            self._provider_var.set(cfg["API_PROVIDER"])
            self._saved_data["API_PROVIDER"] = cfg["API_PROVIDER"]

        # auto-detect Zotero DB
        default_db = Path.home() / 'Zotero' / 'zotero.sqlite'
        if default_db.exists() and not self._values["ZOTERO_DB"].get():
            self._values["ZOTERO_DB"].set(str(default_db))
            self._saved_data["ZOTERO_DB"] = str(default_db)

        self._build()
        self._render_step()
        self.update_idletasks()
        # Center on screen
        x = (self.winfo_screenwidth()  - 560) // 2
        y = (self.winfo_screenheight() - 640) // 2
        self.geometry(f"560x640+{x}+{y}")

    # ── Layout skeleton ──────────────────────
    def _build(self):
        # Progress bar area
        self._prog_frame = tk.Frame(self, bg=BG, padx=36)
        self._prog_frame.pack(fill="x", pady=(16, 8))

        # Step dots
        self._dot_frame = tk.Frame(self._prog_frame, bg=BG)
        self._dot_frame.pack()
        self._dots = []
        for i in range(len(self.STEPS)):
            d = tk.Label(self._dot_frame, text="●", font=("Segoe UI", 9),
                         bg=BG, fg=FG_LIGHT)
            d.pack(side="left", padx=4)
            self._dots.append(d)

        # Bottom bar (packed first at the bottom to remain visible)
        bottom_border = tk.Frame(self, bg=BORDER, height=1)
        bottom_border.pack(side="bottom", fill="x")
        
        nav = tk.Frame(self, bg=BG_CARD, padx=36)
        nav.pack(side="bottom", fill="x", pady=16)

        # Content area (packed next to fill the remaining space in the middle)
        self._content = tk.Frame(self, bg=BG, padx=44)
        self._content.pack(fill="both", expand=True, pady=(12, 16))

        self._back_btn = make_btn_ghost(nav, "← Back", self._prev_step)
        self._back_btn.pack(side="left")

        self._skip_btn = ModernButton(nav, text="Skip", command=self._skip_step,
                                      bg=BG_CARD, fg=FG_DIM, font=FONT_BTN_G,
                                      hover_bg=BG_HOVER, padx=14, pady=8)
        self._skip_btn.pack(side="left", padx=12)

        self._next_btn = make_btn_primary(nav, "Next →", self._next_step)
        self._next_btn.pack(side="right")

    # ── Safe Data Backup/Restore ────────────────
    def _save_current_step_data(self):
        s = self.STEPS[self._step]
        if s.get("type") == "keys":
            for field in ["GEMINI_KEY", "CLAUDE_KEY", "OPENAI_KEY", "DEEPSEEK_KEY"]:
                self._saved_data[field] = self._values[field].get().strip()
        elif s.get("type") == "provider":
            self._saved_data["API_PROVIDER"] = self._provider_var.get()
        else:
            field = s.get("field")
            if field:
                self._saved_data[field] = self._values[field].get().strip()

    # ── Step rendering ───────────────────────
    def _render_step(self):
        # Update dots
        for i, d in enumerate(self._dots):
            d.config(fg=ACCENT if i == self._step else FG_LIGHT)

        # Clear content
        for w in self._content.winfo_children():
            w.destroy()

        s = self.STEPS[self._step]
        is_last = self._step == len(self.STEPS) - 1

        # Restore StringVar values from safe storage before rendering
        if s.get("type") == "keys":
            for field in ["GEMINI_KEY", "CLAUDE_KEY", "OPENAI_KEY", "DEEPSEEK_KEY"]:
                self._values[field].set(self._saved_data[field])
        elif s.get("type") == "provider":
            self._provider_var.set(self._saved_data["API_PROVIDER"])
        else:
            field = s.get("field")
            if field:
                self._values[field].set(self._saved_data[field])

        if s.get("type") == "keys":
            # Icon + title
            tk.Label(self._content, text=s["icon"], font=("Segoe UI", 32), bg=BG).pack(anchor="w")
            tk.Label(self._content, text=s["title"], font=FONT_H1, fg=FG, bg=BG).pack(anchor="w", pady=(4, 0))
            tk.Label(self._content, text=f"Step {self._step + 1} of {len(self.STEPS)}",
                     font=FONT_SMALL, fg=FG_DIM, bg=BG).pack(anchor="w", pady=(2, 10))
            tk.Label(self._content, text=s["desc"], font=FONT_LABEL, fg=FG_MID, bg=BG,
                     justify="left", wraplength=460).pack(anchor="w", pady=(0, 10))

            keys_frame = tk.Frame(self._content, bg=BG)
            keys_frame.pack(fill="x")

            key_fields = [
                ("GEMINI_KEY", "Gemini Key:"),
                ("CLAUDE_KEY", "Claude Key:"),
                ("OPENAI_KEY", "OpenAI Key:"),
                ("DEEPSEEK_KEY", "DeepSeek Key:"),
            ]

            self._key_entries = {}
            for field, label in key_fields:
                row = tk.Frame(keys_frame, bg=BG)
                row.pack(fill="x", pady=6)
                
                lbl = tk.Label(row, text=label, font=FONT_LABEL_B, fg=FG_DIM, bg=BG, width=13, anchor="w")
                lbl.pack(side="left")
                
                var = self._values[field]
                entry = tk.Entry(row, textvariable=var, font=FONT_ENTRY, bg=BG_INPUT, fg=FG,
                                 relief="flat", show="*", insertbackground=FG,
                                 highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT)
                entry.pack(side="left", fill="x", expand=True, ipady=5)
                self._key_entries[field] = entry

            # Option to toggle show/hide keys
            self._showing_keys = False
            self.toggle_lbl = tk.Label(keys_frame, text="Show keys", font=FONT_SMALL, fg=FG_DIM, bg=BG, cursor="hand2")
            self.toggle_lbl.pack(anchor="w", pady=(8, 0))
            self.toggle_lbl.bind("<Button-1>", self._toggle_all_keys)

            self._next_btn.config(text="Next →")
            self._back_btn.config(state="disabled")
            self._skip_btn.config(state="disabled")

        elif s.get("type") == "provider":
            # Automatically detect entered keys and intelligently switch default provider
            gem = self._saved_data.get("GEMINI_KEY", "").strip()
            cld = self._saved_data.get("CLAUDE_KEY", "").strip()
            opn = self._saved_data.get("OPENAI_KEY", "").strip()
            dps = self._saved_data.get("DEEPSEEK_KEY", "").strip()
            
            active_providers = []
            if gem: active_providers.append("gemini")
            if cld: active_providers.append("claude")
            if opn: active_providers.append("openai")
            if dps: active_providers.append("deepseek")
            
            # If only one provider key is supplied, auto-select it as the default choice
            if len(active_providers) == 1:
                self._provider_var.set(active_providers[0])
                self._saved_data["API_PROVIDER"] = active_providers[0]

            # Icon + title
            tk.Label(self._content, text=s["icon"], font=("Segoe UI", 32), bg=BG).pack(anchor="w")
            tk.Label(self._content, text=s["title"], font=FONT_H1, fg=FG, bg=BG).pack(anchor="w", pady=(4, 0))
            tk.Label(self._content, text=f"Step {self._step + 1} of {len(self.STEPS)}",
                     font=FONT_SMALL, fg=FG_DIM, bg=BG).pack(anchor="w", pady=(2, 10))
            tk.Label(self._content, text=s["desc"], font=FONT_LABEL, fg=FG_MID, bg=BG,
                     justify="left", wraplength=460).pack(anchor="w", pady=(0, 18))

            prov_frame = tk.Frame(self._content, bg=BG)
            prov_frame.pack(fill="x", pady=10)

            providers = [
                ("gemini", "Google Gemini"),
                ("claude", "Anthropic Claude"),
                ("openai", "OpenAI"),
                ("deepseek", "DeepSeek")
            ]

            for val, name in providers:
                rb = ModernRadiobutton(prov_frame, text=name, variable=self._provider_var, value=val,
                                       bg=BG, fg=FG_MID, font=FONT_LABEL)
                rb.pack(anchor="w", pady=6)

            self._next_btn.config(text="Next →")
            self._back_btn.config(state="normal")
            self._skip_btn.config(state="disabled")

        else:
            # Icon + title
            tk.Label(self._content, text=s["icon"],
                     font=("Segoe UI", 32), bg=BG).pack(anchor="w")
            tk.Label(self._content, text=s["title"],
                     font=FONT_H1, fg=FG, bg=BG).pack(anchor="w", pady=(4, 0))

            # Step counter
            tk.Label(self._content,
                     text=f"Step {self._step + 1} of {len(self.STEPS)}",
                     font=FONT_SMALL, fg=FG_DIM, bg=BG).pack(anchor="w", pady=(2, 10))

            # Description
            tk.Label(self._content, text=s["desc"],
                     font=FONT_LABEL, fg=FG_MID, bg=BG,
                     justify="left", wraplength=460).pack(anchor="w", pady=(0, 18))

            # Input field
            field_row = tk.Frame(self._content, bg=BG)
            field_row.pack(fill="x")

            tk.Label(field_row, text=s["label"],
                     font=FONT_SEC, fg=FG_DIM, bg=BG).pack(anchor="w", pady=(0, 6))

            entry_row = tk.Frame(field_row, bg=BG)
            entry_row.pack(fill="x")

            var = self._values[s["field"]]
            entry = tk.Entry(entry_row, textvariable=var,
                             font=FONT_ENTRY, bg=BG_INPUT, fg=FG,
                             relief="flat", insertbackground=FG,
                             highlightthickness=1,
                             highlightbackground=BORDER,
                             highlightcolor=ACCENT)
            entry.pack(side="left", fill="x", expand=True, ipady=7)
            entry.focus_set()

            if s["browse"]:
                make_btn_ghost(entry_row, "Browse…",
                               lambda f=s["field"]: self._browse(f)
                               ).pack(side="left", padx=(8, 0))

            # Next button label
            self._next_btn.config(text="Finish & Save ✓" if is_last else "Next →")
            self._back_btn.config(state="normal" if self._step > 0 else "disabled")

            # Skip not shown for required steps
            self._skip_btn.config(state="disabled" if s.get("required") else "normal")

    def _toggle_all_keys(self, event):
        self._showing_keys = not self._showing_keys
        show = "" if self._showing_keys else "*"
        for entry in self._key_entries.values():
            entry.config(show=show)
        self.toggle_lbl.config(text="Hide keys" if self._showing_keys else "Show keys")

    def _browse(self, field):
        cur = self._values[field].get()
        step_cfg = next((s for s in self.STEPS if s.get("field") == field), {})
        if step_cfg.get("browse") == "file":
            initial_dir = str(Path(cur).parent) if cur and os.path.exists(cur) else os.path.expanduser("~")
            path = filedialog.askopenfilename(
                initialdir=initial_dir,
                filetypes=[("SQLite Database", "*.sqlite"), ("All Files", "*.*")],
                parent=self,
            )
        else:
            path = filedialog.askdirectory(initialdir=cur or os.path.expanduser("~"), parent=self)
        if path:
            self._values[field].set(path)
            self._saved_data[field] = path

    # ── Navigation ───────────────────────────
    def _next_step(self):
        self._save_current_step_data()

        s = self.STEPS[self._step]
        if s.get("type") == "keys":
            # Must have at least one key to continue!
            gem = self._saved_data["GEMINI_KEY"]
            cld = self._saved_data["CLAUDE_KEY"]
            opn = self._saved_data["OPENAI_KEY"]
            dps = self._saved_data["DEEPSEEK_KEY"]
            if not (gem or cld or opn or dps):
                messagebox.showwarning("Required",
                    "At least one API Key must be provided to continue.",
                    parent=self)
                return
        elif s.get("required") and not self._saved_data[s["field"]]:
            messagebox.showwarning("Required",
                f"{s['title']} is required to continue.",
                parent=self)
            return
            
        if self._step < len(self.STEPS) - 1:
            self._step += 1
            self._render_step()
        else:
            self._finish()

    def _skip_step(self):
        self._save_current_step_data()
        if self.STEPS[self._step].get("required"):
            return
        if self._step < len(self.STEPS) - 1:
            self._step += 1
            self._render_step()
        else:
            self._finish()

    def _prev_step(self):
        self._save_current_step_data()
        if self._step > 0:
            self._step -= 1
            self._render_step()

    def _finish(self):
        self._save_current_step_data()

        # Start from the existing config so we preserve all defaults (LIMIT, DUP_MODE, etc.)
        cfg = load_config()

        # Overlay with values entered in the wizard (including intentional clears)
        for field, v in self._saved_data.items():
            if field == "API_PROVIDER":
                continue
            cfg[field] = v

        cfg["API_PROVIDER"] = self._saved_data["API_PROVIDER"]

        # Validate or set the default model for the chosen provider
        provider_display = {
            "gemini": "Google Gemini",
            "claude": "Anthropic Claude",
            "openai": "OpenAI",
            "deepseek": "DeepSeek"
        }
        prov_name_display = provider_display.get(cfg["API_PROVIDER"], "Google Gemini")
        prov_models = PROVIDER_MODELS.get(prov_name_display, [])
        default_model = PROVIDER_DEFAULT_MODELS.get(
            prov_name_display,
            prov_models[len(prov_models) // 2] if prov_models else DEFAULT_MODEL,
        )
        if not cfg.get("MODEL_NAME") or cfg.get("MODEL_NAME") not in prov_models:
            cfg["MODEL_NAME"] = default_model

        if not save_config(cfg):
            return
        self._ok = True
        self.grab_release()
        self.destroy()

    def _on_close(self):
        if not self._ok:
            if self._is_initial:
                if messagebox.askyesno("Exit Setup",
                    "Setup is not complete.\nExit the application?",
                    parent=self):
                    self.master.destroy()
                    sys.exit(0)
            else:
                self.grab_release()
                self.destroy()


# ─────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────
if __name__ == "__main__":
    # Force taskbar icon to display correctly on Windows (overrides default Python shell grouping)
    try:
        import ctypes
        myappid = 'heeyounglee.zoa.1.2.0'
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
    except:
        pass

    try:
        root = tk.Tk(className='ZOA')
        root.title("ZOA")
    except Exception as e:
        if "macOS" in str(e) or "Tcl" in str(e) or "16 (1603)" in str(e):
            print("\n[ERROR] Tcl/Tk version incompatibility detected on macOS.")
            print("Please install Homebrew Python & Tkinter by running:")
            print("    brew install python python-tk\n")
        raise e
    apply_window_icon(root)


    root.withdraw()          # hide main window during setup

    cfg = load_config()
    if not config_is_complete(cfg):
        wizard = SetupWizard(root)
        root.wait_window(wizard)
        # Reload config after wizard saves .env
        CONFIG       = load_config()
        GEMINI_KEY   = CONFIG.get('GEMINI_KEY', '')
        CLAUDE_KEY   = CONFIG.get('CLAUDE_KEY', '')
        OPENAI_KEY   = CONFIG.get('OPENAI_KEY', '')
        DEEPSEEK_KEY = CONFIG.get('DEEPSEEK_KEY', '')
        API_PROVIDER = CONFIG.get('API_PROVIDER', 'gemini')
        PDF_PATH     = CONFIG.get('PDF_PATH', '')
        OBS_PATH     = CONFIG.get('OBS_PATH', '')
        ZOTERO_DB    = CONFIG.get('ZOTERO_DB', '')
        MODEL_NAME   = CONFIG.get('MODEL_NAME', DEFAULT_MODEL)

    root.deiconify()         # show main window
    ZOAApp(root)
    root.mainloop()
