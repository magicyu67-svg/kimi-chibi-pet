import re

ANSI_RE = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\))")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

PATH_RE = re.compile(
    r"(?<![\w.])(?:[A-Za-z]:[\\/]|\\\\|/|\./|\.\./)?"
    r"(?:[\w.()\-一-鿿]+[\\/])+[\w.()\-一-鿿]+(?:\.[\w]{1,10})?"
)
TRAIL_PUNCT = "，。；：、！？）】》”’\"'.,;:!?)]}"

GENERIC_RUNNING = {
    "", "running", "in_progress", "in progress", "processing", "busy", "active",
    "工作中", "进行中", "正在运行", "正在工作", "运行中", "处理中", "执行中", "工作中...",
}

DEFAULT_TEXT = {
    "idle": "休息中",
    "success": "已完成",
    "error": "未提供错误详情",
    "permission": "等待你授权",
}


def strip_ansi(text: str) -> str:
    if not text:
        return ""
    return ANSI_RE.sub("", str(text))


def clean_whitespace(text: str) -> str:
    text = CONTROL_RE.sub("", strip_ansi(text))
    return re.sub(r"\s+", " ", text).strip()


def _basename(p: str) -> str:
    parts = re.split(r"[\\/]+", p)
    for part in reversed(parts):
        if part:
            return part
    return p


def _looks_like_real_path(token: str) -> bool:
    core = token.rstrip(TRAIL_PUNCT)
    if len(core) < 4:
        return False
    if re.match(r"^(?:[A-Za-z]:[\\/]|\\\\|/|\./|\.\./)", core):
        return True
    slashes = core.count("/") + core.count("\\")
    last = re.split(r"[\\/]", core)[-1]
    return slashes >= 2 or ("." in last and slashes >= 1)


def shorten_paths(text: str) -> tuple[str, list[str]]:
    found: list[str] = []

    def repl(m: re.Match) -> str:
        raw = m.group(0)
        core = raw.rstrip(TRAIL_PUNCT)
        tail = raw[len(core):]
        if not _looks_like_real_path(core):
            return raw
        found.append(core)
        return _basename(core) + tail

    return PATH_RE.sub(repl, text), found


def clean_action_text(text: str, shorten: bool = True) -> tuple[str, list[str]]:
    cleaned = clean_whitespace(text)
    if not shorten:
        return cleaned, []
    short, paths = shorten_paths(cleaned)
    return short, paths


def is_generic_running(text: str) -> bool:
    return clean_whitespace(text).lower() in GENERIC_RUNNING


def normalize_state_text(state: str, action: str, detail: str) -> tuple[str, str]:
    short_action, paths = clean_action_text(action, shorten=True)
    full_action = clean_whitespace(action)
    short_detail, detail_paths = clean_action_text(detail, shorten=True)
    extra_paths = paths + [p for p in detail_paths if p not in paths]

    if state == "running" and is_generic_running(short_action):
        short_action = "正在工作（未提供具体步骤）"

    return short_action, short_detail, extra_paths, full_action


def main_display_text(state: str, action: str, detail: str) -> tuple[str, str]:
    was_offline = state in ("stale", "offline")
    if was_offline:
        state = "idle"
    short_action, short_detail, extra_paths, full_action = normalize_state_text(state, action, detail)
    if state == "idle":
        main = "休息中"
    elif state == "running":
        main = short_action or "正在工作（未提供具体步骤）"
    elif state == "success":
        if not short_action:
            main = DEFAULT_TEXT["success"]
        elif short_action.startswith("正在") and not short_action.startswith("正在工作（"):
            main = "已完成" + short_action[2:]
        else:
            main = short_action
    elif state == "error":
        main = short_detail or short_action or DEFAULT_TEXT["error"]
    elif state == "permission":
        main = short_action or DEFAULT_TEXT["permission"]
    else:
        main = short_action or "休息中"

    tip_lines = [main]
    if (was_offline or main != full_action) and full_action and full_action != main:
        prefix = "最后记录: " if was_offline else "动作: "
        tip_lines.append(prefix + full_action)
    if extra_paths:
        tip_lines.append("完整路径:\n" + "\n".join(dict.fromkeys(extra_paths)))
    full_detail = clean_whitespace(detail)
    if full_detail and full_detail not in main and full_detail != full_action:
        tip_lines.append("详情: " + full_detail)
    return main, "\n".join(tip_lines)


def wrap_elide_lines(text: str, measure, max_width: float, max_lines: int = 2) -> list[str]:
    text = clean_whitespace(text)
    if not text:
        return []
    lines: list[str] = []
    pos = 0
    n = len(text)
    ellipsis = "…"
    while pos < n and len(lines) < max_lines:
        line = ""
        last_break = -1
        i = pos
        while i < n:
            ch = text[i]
            cand = line + ch
            if measure(cand) > max_width and line:
                break
            line = cand
            if ch in " \t":
                last_break = len(line)
            i += 1
        if i >= n:
            lines.append(line.strip())
            pos = n
            break
        if len(lines) == max_lines - 1:
            while line and measure(line + ellipsis) > max_width:
                line = line[:-1]
            lines.append(line.rstrip() + ellipsis)
            pos = n
            break
        cut = i
        if last_break > 0 and last_break >= len(line) // 2:
            cut = pos + last_break
        seg = text[pos:cut].strip()
        lines.append(seg)
        pos = cut
        while pos < n and text[pos] == " ":
            pos += 1
    return lines
