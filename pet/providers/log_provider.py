import re
from datetime import datetime
from pathlib import Path

from .base import (
    SourceUnavailableError,
    StatusProvider,
    make_status,
    normalize_state,
    to_epoch_seconds,
)
from .tail_reader import IncrementalTail
from ..text_clean import clean_whitespace, strip_ansi


class LogProvider(StatusProvider):
    def __init__(self, cfg: dict, base_dir: str | Path):
        self.cfg = cfg
        p = Path(cfg.get("path", "app.log")).expanduser()
        self.path = p if p.is_absolute() else (Path(base_dir) / p)
        self.source_label = str(self.path)
        self.tail = IncrementalTail(
            self.path,
            initial_tail_bytes=int(cfg.get("initial_tail_bytes", 256 * 1024)),
            max_chunk_bytes=int(cfg.get("max_chunk_bytes", 512 * 1024)),
        )
        self.rules = []
        for r in cfg.get("rules", []):
            try:
                self.rules.append((re.compile(r["pattern"]), r))
            except re.error as e:
                raise ValueError(f"无效日志正则 {r.get('pattern')!r}: {e}") from e
        self.state_rules = []
        for r in cfg.get("state_rules", []):
            self.state_rules.append((re.compile(r["pattern"]), r))
        ts_re = cfg.get("timestamp_regex")
        self.ts_re = re.compile(ts_re) if ts_re else None
        self.ts_format = cfg.get("timestamp_format")
        self.state_map = cfg.get("state_map") or {}
        self.state = cfg.get("initial_state", "idle")
        self.action = ""
        self.detail = ""
        self.last_ts = None

    def _parse_ts(self, line: str) -> float | None:
        if not self.ts_re:
            return None
        m = self.ts_re.search(line)
        if not m:
            return None
        raw = m.group("ts") if "ts" in m.groupdict() else m.group(1)
        if self.ts_format and raw:
            try:
                return datetime.strptime(raw, self.ts_format).astimezone().timestamp()
            except ValueError:
                return None
        return to_epoch_seconds(raw)

    def _apply_rule(self, m: re.Match, rule: dict, line: str) -> None:
        if rule.get("state"):
            self.state = normalize_state(rule["state"], self.state_map, self.state)
        group = rule.get("action_group")
        template = rule.get("action_template")
        has_action = ("action_template" in rule) or ("action_group" in rule) or rule.get("use_line", True)
        if "action_group" in rule and "action_template" not in rule:
            has_action = True
        if "state" in rule and "action_template" not in rule and "action_group" not in rule and rule.get("state_only"):
            has_action = False
        if not has_action:
            return
        try:
            if template:
                text = m.expand(template)
            elif group is not None:
                text = m.group(group) or ""
            else:
                text = line
        except (IndexError, KeyError):
            text = line
        cleaned = clean_whitespace(text)
        if cleaned:
            self.action = cleaned
            if rule.get("detail_template"):
                try:
                    self.detail = clean_whitespace(m.expand(rule["detail_template"]))
                except (IndexError, KeyError):
                    pass
            elif self.state == "error" and group is not None:
                self.detail = cleaned
            elif self.state != "error":
                self.detail = ""

    def poll(self) -> dict:
        if not self.path.exists():
            raise SourceUnavailableError(f"日志文件不存在: {self.path}")
        try:
            mtime = self.path.stat().st_mtime
            lines = self.tail.read_new_lines()
        except OSError as e:
            raise SourceUnavailableError(f"读取日志失败: {e}") from e

        for raw_line in lines:
            if not raw_line.strip():
                continue
            line = strip_ansi(raw_line)
            ts = self._parse_ts(line)
            matched = False
            for rx, rule in self.rules:
                m = rx.search(line)
                if m:
                    self._apply_rule(m, rule, line)
                    if ts is not None:
                        self.last_ts = ts
                    matched = True
                    if not rule.get("continue_matching", False):
                        break
            if not matched:
                for rx, rule in self.state_rules:
                    m = rx.search(line)
                    if m:
                        if rule.get("state"):
                            self.state = normalize_state(rule["state"], self.state_map, self.state)
                        if ts is not None:
                            self.last_ts = ts
                        break

        if self.last_ts is None:
            self.last_ts = mtime
        elif lines and self.tail.last_read_bytes > 0 and not self.ts_re:
            self.last_ts = max(self.last_ts, mtime)

        return make_status(self.state, self.action, self.detail, self.last_ts)
