import json
import logging
from pathlib import Path
import time
import tomllib
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

log = logging.getLogger(__name__)

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def format_effort(effort: str | None) -> str:
    s = (effort or "").strip()
    if not s:
        return ""
    mapping = {"low": "Low", "medium": "Medium", "high": "High", "max": "Max", "xhigh": "XHigh", "none": "Off", "off": "Off"}
    return mapping.get(s.lower(), s[:1].upper() + s[1:])


def format_max_tokens(n: int | float) -> str:
    v = float(n)
    if v >= 1_048_000 and abs(v / 1048576 - round(v / 1048576)) < 0.01:
        return f"{round(v / 1048576)}M"
    if v >= 1_000_000:
        return f"{v / 1_000_000:.2f}M"
    if v >= 1000:
        return f"{round(v / 1000)}k"
    return str(int(v))


def format_context_line(used: int | float, max_tokens: int | float) -> str:
    used_i = int(round(used))
    max_i = int(round(max_tokens))
    ratio_pct = (used_i / max_i * 100.0) if max_i > 0 else 0.0
    return f"~{round(used_i / 1000.0)}k / {format_max_tokens(max_i)}（{ratio_pct:.1f}%）"


def context_level(ratio: float) -> str:
    if ratio < 0.5:
        return "green"
    if ratio <= 0.8:
        return "yellow"
    return "red"


def model_tag_text(model_display: str | None, effort: str | None) -> str:
    m = (model_display or "").strip()
    e = format_effort(effort)
    if m and e:
        return f"{m} · {e}"
    return m or e or ""


class KimiRuntimeInfoReader:
    """Reads real model/context data from Kimi Code's loopback server, config.toml and wire events.
    Bearer token is ONLY attached to 127.0.0.1/localhost URLs and never sent anywhere else.
    """

    def __init__(self, kimi_home: str | Path | None = None):
        self.kimi_home = Path(kimi_home) if kimi_home else (Path.home() / ".kimi-code")
        self._base_urls: list[str] = []
        self._good_base: str | None = None
        self._token: str | None = None
        self._bases_refresh = 0.0
        self._models_cache: dict[str, dict] = {}
        self._models_cache_at = 0.0
        self._toml_cache: dict | None = None
        self._toml_mtime: float = -1.0
        self._unavailable_until: float = 0.0

    def _read_token(self) -> str:
        if self._token is None:
            try:
                self._token = (self.kimi_home / "server.token").read_text(encoding="utf-8").strip()
            except OSError:
                self._token = ""
        return self._token or ""

    def _candidate_bases(self) -> list[str]:
        now = time.monotonic()
        if self._base_urls and now - self._bases_refresh < 15.0:
            return self._base_urls
        bases: list[str] = []
        if self._good_base:
            bases.append(self._good_base)
        inst_dir = self.kimi_home / "server" / "instances"
        files = []
        if inst_dir.exists():
            files = sorted(inst_dir.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        for f in files[:5]:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                host = str(d.get("host") or "127.0.0.1")
                port = d.get("port")
                if host in LOOPBACK_HOSTS and port:
                    b = f"http://127.0.0.1:{int(port)}"
                    if b not in bases:
                        bases.append(b)
            except (OSError, ValueError, TypeError):
                continue
        try:
            rc = json.loads((self.kimi_home / "server" / "rc.json").read_text(encoding="utf-8"))
            u = str(rc.get("local_origin") or "")
            if urlparse(u).hostname in LOOPBACK_HOSTS and u not in bases:
                bases.append(u)
        except (OSError, ValueError):
            pass
        self._base_urls = bases
        self._bases_refresh = now
        return bases

    def _get_json(self, path: str) -> dict | None:
        if time.monotonic() < self._unavailable_until:
            return None
        token = self._read_token()
        any_conn_error = False
        for base in self._candidate_bases():
            parsed = urlparse(base)
            if parsed.hostname not in LOOPBACK_HOSTS or parsed.scheme != "http":
                continue
            req = Request(base + path, headers={"Authorization": f"Bearer {token}"} if token else {})
            try:
                with urlopen(req, timeout=0.8) as resp:
                    body = json.loads(resp.read().decode("utf-8"))
                    if isinstance(body, dict) and body.get("code", 0) == 0:
                        self._good_base = base
                        return body.get("data")
                    return None
            except (OSError, ValueError, HTTPError, URLError) as e:
                log.debug("本地接口 %s%s 读取失败: %s", base, path, e)
                self._good_base = None
                if isinstance(e, OSError) and not isinstance(e, HTTPError):
                    any_conn_error = True
                continue
        self._bases_refresh = 0.0
        if any_conn_error:
            self._unavailable_until = time.monotonic() + 8.0
        return None

    def fetch_pending_approval(self, session_id: str) -> dict | None:
        from .text_clean import clean_whitespace
        if not session_id:
            return None
        try:
            data = self._get_json(f"/api/v1/sessions/{session_id}/interactions")
        except Exception as e:
            log.debug("查询待授权交互失败: %s", e)
            return None
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            return None
        approvals = [it for it in data["items"] if isinstance(it, dict) and it.get("kind") == "approval"]
        if not approvals:
            return {"pending": False}
        it = approvals[0]
        req = it.get("request") or {}
        tool_name = clean_whitespace(str(req.get("tool_name") or "")) or "工具"
        action = clean_whitespace(str(req.get("action") or ""))
        if not action:
            action = f"等待授权: {tool_name}"

        detail_parts = [f"待授权工具: {tool_name}"]
        tid = req.get("tool_input_display")
        if isinstance(tid, dict):
            bits = []
            for k in ("command", "path", "file_path", "operation", "cwd"):
                v = tid.get(k)
                if v is not None and str(v).strip():
                    bits.append(f"{k}={clean_whitespace(str(v))[:200]}")
            detail_parts.append("；".join(bits) if bits else clean_whitespace(json.dumps(tid, ensure_ascii=False)[:200]))
        elif tid is not None and str(tid).strip():
            detail_parts.append(clean_whitespace(str(tid))[:300])
        ad = req.get("approval_detail")
        if ad is not None:
            detail_parts.append("说明: " + clean_whitespace(ad if isinstance(ad, str) else json.dumps(ad, ensure_ascii=False))[:300])

        return {
            "pending": True,
            "action": action,
            "detail": "\n".join(p for p in detail_parts if p),
            "count": len(approvals),
            "created_at": it.get("created_at"),
            "interaction_id": it.get("interaction_id") or "",
        }

    def _models_map(self) -> dict[str, dict]:
        now = time.monotonic()
        if self._models_cache and now - self._models_cache_at < 60.0:
            return self._models_cache
        data = self._get_json("/api/v1/models")
        if isinstance(data, dict) and isinstance(data.get("items"), list):
            self._models_cache = {str(m.get("model")): m for m in data["items"] if isinstance(m, dict) and m.get("model")}
            self._models_cache_at = now
        return self._models_cache

    def _config_toml(self) -> dict:
        p = self.kimi_home / "config.toml"
        try:
            mt = p.stat().st_mtime
        except OSError:
            return self._toml_cache or {}
        if self._toml_cache is None or mt != self._toml_mtime:
            try:
                with open(p, "rb") as f:
                    self._toml_cache = tomllib.load(f)
                self._toml_mtime = mt
            except (OSError, ValueError, tomllib.TOMLDecodeError):
                pass
        return self._toml_cache or {}

    def display_name_for(self, model_id: str) -> str:
        if not model_id:
            return ""
        m_cfg = (self._config_toml().get("models") or {}).get(model_id) or {}
        mm = self._models_map().get(model_id) or {}
        disp = str(mm.get("display_name") or m_cfg.get("display_name") or "").strip()
        if disp:
            return disp
        return str(m_cfg.get("model") or model_id).split("/")[-1]

    def fetch(self, session_id: str, fallback: dict | None = None, allow_input_fallback: bool = True) -> dict:
        fallback = fallback or {}
        model_id = fallback.get("model_id") or ""
        context_used = None
        context_max = None
        source_notes = []

        if session_id:
            summ = self._get_json(f"/api/v1/sessions/{session_id}/context/summary")
            if isinstance(summ, dict):
                tok = summ.get("tokens") or {}
                u, mx = tok.get("used"), tok.get("max")
                if isinstance(u, (int, float)) and u >= 0:
                    context_used = int(u)
                if isinstance(mx, (int, float)) and mx > 0:
                    context_max = int(mx)
                if summ.get("model"):
                    model_id = str(summ["model"])
                if context_used is not None:
                    source_notes.append("本地 context/summary")

        if context_used is None and allow_input_fallback and fallback.get("context_used") is not None:
            context_used = int(fallback["context_used"])
            source_notes.append("wire usage 输入token")

        toml = self._config_toml()
        models_toml = toml.get("models") or {}
        m_cfg = models_toml.get(model_id) or {}

        if context_max is None and m_cfg.get("max_context_size"):
            context_max = int(m_cfg["max_context_size"])
        if context_max is None and model_id:
            mm = self._models_map().get(model_id) or {}
            if mm.get("max_context_size"):
                context_max = int(mm["max_context_size"])

        display_name = ""
        if model_id:
            mm = self._models_map().get(model_id) or {}
            display_name = str(mm.get("display_name") or m_cfg.get("display_name") or "").strip()
            if not display_name:
                raw_m = str(m_cfg.get("model") or model_id)
                display_name = raw_m.split("/")[-1]

        effort = fallback.get("thinking_effort") or m_cfg.get("default_effort") or (toml.get("thinking") or {}).get("effort") or ""

        return {
            "model_id": model_id,
            "model_display": display_name,
            "thinking_effort": str(effort or ""),
            "context_used": context_used,
            "context_max": context_max,
            "context_source": "、".join(source_notes) if source_notes else "",
        }
