# 配置手册（数据源、字段映射、日志规则与常见问题）

## 1. 配置文件位置与优先级

`config.json` 按以下顺序解析（也可通过 `--config 路径` 显式指定）：

1. 命令行 `--config` 指定的路径；
2. **源码运行**（非 PyInstaller 打包）：优先项目根目录（`pet/` 同级）下的 `config.json`；
3. **打包成 exe 运行**：
   - exe 放在普通文件夹（如 `D:\Apps\DesktopPet`）时：读取/生成 **exe 同级目录**的 `config.json`，位置记忆、日志和立绘缓存也都写在该文件夹；
   - exe 直接放在桌面根目录时：为避免桌面散满文件，配置、位置记忆、日志与生成立绘统一写入 **`%APPDATA%\DesktopPet`**（首次启动自动迁移桌面原有的 `config.json` 和 `window_state.json`）。

命令行参数：

| 参数 | 说明 |
| --- | --- |
| `--config PATH` | 指定配置文件路径 |
| `--demo` | 启动即进入演示模式（卡片带「演示」徽标） |
| `--demo-phase PHASE` | 指定演示初始阶段：`idle` / `running` / `success` / `error` / `stale` / `permission` |
| `--reprep` | 启动时强制重新处理所有立绘（抠图/裁边） |
| `--self-test` | 自检模式：初始化后自动退出（返回码 0），不影响正在运行的实例，也不修改正式位置记忆 |

---

## 2. 通用监控与超时配置

```json
{
  "poll_interval_ms": 2000,
  "stale_timeout_seconds": 15,
  "stale_timeout_states": ["running"]
}
```

- 界面只显示 `休息中` / `工作中` / `已完成` / `出错` / `需要授权`，**不显示「已断开」字样和百分比进度条**。
- `stale_timeout_seconds` 默认 `15`：当 `state` 在 `stale_timeout_states`（默认仅 `["running"]`）内、超过 15 秒 `updated_at` 未推进时，卡片安静回到「休息中」（不假报完成、不显示断开），原因和最后动作保留在悬停 tooltip 中。
- **Kimi 源默认关闭超时切走**：`kimi_wire` 源默认 `stale_timeout_seconds: 0`（在 `source` 内单独设置）。因此长命令执行或长思考期间只要没有收到 `turn.ended` / `turn.cancel`，桌宠始终保持「工作中」，不会因为长时间无新日志而误报空闲或断开。
- 若想让已完成卡片 N 秒后手动处理：右键菜单提供「切换到休息模式（新任务自动恢复）」，手动休息不会被重复推送的 `completed` 打断，一旦进入 `running` 或 `permission` 立即退出手动休息。

---

## 3. `source.type` 之一：`kimi_wire`（默认）

```json
{
  "source": {
    "type": "kimi_wire",
    "path": "",
    "stale_timeout_seconds": 0,
    "runtime_info": true,
    "ws_live": true,
    "detect_permission": true
  }
}
```

- `path`：留空自动发现 `~/.kimi-code/sessions/*/*/agents/main/wire.jsonl` 中最近活跃的会话（当前会话有进行中任务时锁定该会话不跳走）；也可填具体的 `wire.jsonl` 路径或会话目录。
- 状态映射（来自真实事件）：
  - `turn.prompt` / `step.begin` / `tool.call` → `running`（工作中）；
  - 工具调用动作：`Read`→正在读取、`Edit`→正在修改、`Write`→正在写入、`Bash`→`正在工作: <真实命令>`、`Grep`/`Glob`/`WebSearch`/`FetchURL` 等取真实参数；思考阶段尚无工具调用显示「正在工作（未提供具体步骤）」；
  - `turn.ended` 且 `reason == "completed"` → `success`（已完成）；`reason` 为取消类或 `turn.cancel` / `prompt.aborted` → `idle`（休息中）；`error`/`failed` → `error`（出错）。
- `ws_live: true`（默认）：后台线程订阅本机 WebSocket 实时推送模型、思考强度与上下文 token（可设 `false` 关闭并仅走轮询）。上下文圆环采用**单一口径粘性缓存**（WebSocket 值在会话静止期间不做过期切换、HTTP 偶发失败沿用上次成功值，绝不与 wire `usage.record` 口径来回混用），叠加 0.15% 输入死区与平滑缓动，避免圆弧自己上下抖动；只有真实上下文增减（如压缩上下文）时才平滑变化。
- `runtime_info: true`（默认）：从本机 Kimi Code 内置回环服务 `http://127.0.0.1:<port>` 读取：
  - `GET /api/v1/sessions/{sid}/context/summary` → `tokens.used` / `tokens.max`（与右侧上下文面板同源）、当前 `model`；
  - `GET /api/v1/models` → `display_name`（如 `K3.2 Flash`）、`max_context_size`；
  - **思考强度与模型实时来源**：内置纯标准库后台线程 WebSocket 客户端（`pet/ws_client.py`，不增加第三方依赖）连接 `ws://127.0.0.1:<port>/api/v1/ws`，订阅当前会话后接收后端实时推送的 `agent` 帧（`thinking` 为后端 `getEffectiveThinkingLevel()` 实时生效值、`model` 为当前模型）与 `context` 帧（`context_tokens` / `max_context_tokens` 实时上下文占用），选择器切换后毫秒级收到推送、每 2 秒刷到卡片上；WebSocket 断开时自动重连并回退 `wire.jsonl` / `config.toml` 值，全程不在 UI 线程做网络读取。
  - 本地接口令牌 `server.token` 仅放在发往回环地址的 HTTP 请求头里，并严格校验目标主机为 `127.0.0.1`/`localhost`。
- `detect_permission: true`（默认）：查询 `GET /api/v1/sessions/{sid}/interactions`，当 `items` 中有 `kind == "approval"` 项时进入 `permission`（需要授权）状态，显示真实 `request.action`、抱臂立绘与「我没权限」持续气泡，批准后自动恢复。

---

## 4. `source.type` 之二：`json`（本地 JSON 文件）

被监控文件示例 `status.json`：

```json
{
  "status": "执行中",
  "current_step": "正在修改 D:/my_task/src/app.py",
  "error_message": "",
  "updated_at": "2026-12-28T20:30:00+08:00"
}
```

对应配置：

```json
{
  "source": {
    "type": "json",
    "path": "D:/my_task/status.json",
    "state_field": "status",
    "action_field": "current_step",
    "detail_field": "error_message",
    "updated_at_field": "updated_at",
    "state_map": {
      "空闲": "idle",
      "执行中": "running",
      "搞定": "success",
      "异常": "error"
    }
  }
}
```

- 字段名支持点号嵌套（如 `"data.state"`）。
- 内置状态别名（大小写不敏感）已覆盖常见英文（`idle/waiting/running/in_progress/done/completed/failed/error/...`）与中文（`空闲/等待中/运行中/正在工作/已完成/失败/出错/...`），`state_map` 可覆盖自定义值。
- `updated_at` 支持 ISO8601 或秒/毫秒时间戳；缺省时回退文件 mtime。
- 写到一半的无效 JSON：保留上一次解析成功的数据与原时间戳，不会崩溃或编造动作；持续写不完超时才回休息中。建议写入方使用「写 `.tmp` 后 `os.replace`」原子写文件。
- 可选 `source` 扩展字段 `model_id`/`model_display`/`thinking_effort`/`context_used`/`context_max`：如果你的 JSON 本身带有这些字段，也可以在数据里直接提供。

---

## 5. `source.type` 之三：`log`（文本日志正则提取）

```json
{
  "source": {
    "type": "log",
    "path": "D:/my_task/run.log",
    "initial_tail_bytes": 262144,
    "max_chunk_bytes": 524288,
    "timestamp_regex": "^(?P<ts>\\d{4}-\\d{2}-\\d{2}[ T]\\d{2}:\\d{2}:\\d{2})",
    "timestamp_format": "%Y-%m-%d %H:%M:%S",
    "rules": [
      { "pattern": "(?:正在读取|Reading file)\\s+(.+)", "state": "running", "action_template": "正在读取 \\1" },
      { "pattern": "(?:正在修改|Editing)\\s+(.+)", "state": "running", "action_template": "正在修改 \\1" },
      { "pattern": "pytest|Running tests", "state": "running", "action_template": "正在工作: 运行测试" },
      { "pattern": "Traceback|ERROR|FAILED", "state": "error" },
      { "pattern": "task completed|全部完成", "state": "success", "state_only": true }
    ]
  }
}
```

规则字段说明：

| 字段 | 作用 |
| --- | --- |
| `pattern` | 必填，Python `re` 正则；匹配前先去除日志行里的 ANSI 颜色控制码 |
| `state` | 可选，该行对应状态（`idle`/`running`/`success`/`error`，支持中文自动归一） |
| `action_template` | 动作模板，支持 `\1`、`\g<name>` 引用捕获组（JSON 里写 `\\1`） |
| `action_group` | 或直接指定捕获组序号提取动作文本（如 `1`） |
| 默认行为 | 两者都不填时，动作取整行清洗后的文本 |
| `state_only: true` | 只更新状态、保留上一条动作文本（适合「完成标记」行） |
| `continue_matching: true` | 同一行继续匹配后续规则（默认命中首条即停） |
| `timestamp_regex` / `timestamp_format` | 提取日志行内真实时间戳；不配置时使用日志文件 mtime |

**增量读取保证**（`IncrementalTail`）：

- 首次只读末尾 `initial_tail_bytes`（默认 256KB）并跳过首个半行，不做全文件扫描；
- 之后按字节偏移 `seek(offset)` 只读新增内容；文件大小小于偏移判为截断清空，文件头指纹变化判为轮替换文件，自动归零重读；
- 不以 `\n` 结尾的半行留在内存中不消费，写完整行后才解析；
- 相邻两次相同动作文本不会重复触发气泡或跳跃动画。

---

## 6. 网页状态来源与本地桥接（不依赖 OCR）

如果状态在网页上且没有公开 API，优先本地桥接，不要用 OCR 冒充真实进度：

```bat
python tools/bridge_server.py --port 18923 --out D:/bridge/status.json
```

桥服务只监听 `127.0.0.1`，原子写入 JSON。浏览器脚本（如 Tampermonkey 油猴脚本读取网页真实 DOM 状态元素）在读到真实状态时执行：

```javascript
fetch("http://127.0.0.1:18923/status", {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ state: "running", action: realDomText || "", detail: "" })
});
```

然后把 `config.json` 的 `source` 设为 `json` 并指向 `D:/bridge/status.json` 即可。

---

## 7. 安卓蓝牙互联配置

`phone.enabled` 为 `true` 时，桌宠通过 BLE 向安卓接收端发送五种状态和上下文用量。`phone.require_paired` 默认为 `true`：首次使用需在手机端生成 6 位配对码，再从桌宠右键菜单选择“配对新手机”并输入该码。双端保存应用专用 `client_id` 和 `access_token`，之后每个状态包都校验授权凭证，不依赖系统蓝牙绑定。每台手机还广播稳定的应用实例 ID，电脑只自动连接已配对实例，其他手机打开同一 App 不会抢占连接。授权数据连接建立后手机停止 BLE 广播，断开或数据超时后再恢复，以降低与“连接至 Windows”等系统蓝牙功能的资源争用。状态与上下文始终位于同一个数据包；上下文间隔默认为 `0`，监控每次产生状态刷新时，只要上下文数据发生变化就立即发送，没有额外等待。实际更新速度主要受 `poll_interval_ms`（默认 2 秒）和状态源数据刷新速度影响。只有百分比数据时仍按最小百分比变化过滤。

| 字段 | 默认值 | 含义 |
| --- | --- | --- |
| `phone.enabled` | `false` | 是否启用手机互联 |
| `phone.device_name` | `""` | 可选设备名过滤；默认按服务 UUID 识别 |
| `phone.scan_timeout_seconds` | `20` | 每次扫描手机广播的超时时间 |
| `phone.connect_timeout_seconds` | `30` | 每次 GATT 连接的超时时间 |
| `phone.reconnect_seconds` | `3` | 断线后的重连等待时间 |
| `phone.resync_seconds` | `30` | 连接存活时重发最近状态，保证手机页面重启后自动恢复 |
| `phone.context_interval_ms` | `0` | 非休息状态上下文额外发送间隔；`0` 表示跟随状态刷新立即发送 |
| `phone.context_min_delta_pct` | `1` | 只有百分比数据时，非休息状态的最小百分比变化 |
| `phone.idle_context_interval_ms` | `0` | 休息中上下文额外发送间隔；`0` 表示跟随状态刷新立即发送 |
| `phone.idle_context_min_delta_pct` | `1` | 只有百分比数据时，休息中的最小百分比变化 |

`工作中` 数据包不包含 `action` 或 `detail`。安卓端使用前台服务保持接收，五种 Agent 状态在 Android 16 及更高版本通过 `Notification.ProgressStyle` 和 `android.requestPromotedOngoing` 请求 Live Updates 晋级显示。所有状态共用同一条实时通知，完成、需要权限和错误不会额外生成第二条通知；首次进入这些关键状态时，同一通知使用高重要性渠道并允许本次提醒，主动弹出顶部悬浮卡片，后续上下文刷新保持静默；系统通知设置中的应用级“横幅”权限也需开启。上下文占用按 0–24% 绿色、25–49% 蓝色、50–74% 黄色、75–100% 红色显示，权限和错误固定红色，休息与断连固定灰色；旧版安卓使用系统普通进度条。首次使用需授予“附近的设备”和通知权限；若系统禁用通知晋级，还需在应用通知设置中开启“实时动态”（本机显示为“流体云显示实时活动”）。桌面手动休息会立即同步到手机；手机连续 40 秒未收到数据时显示灰色未连接（每 2 秒检查一次），重新收到数据后自动恢复。Live Updates 胶囊仅在工作中显示上下文百分比，其他状态显示当前状态文字。

---

## 8. 常见问题排查

| 问题 | 排查方法 |
| --- | --- |
| 卡片长时间停在「已完成」 | 这是设计行为：完成后保留最后完成信息，直到新任务开始、手动切休息或取消事件 |
| 命令执行很久一直显示「正在工作: ...」 | Kimi 源默认关闭超时切走（`stale_timeout_seconds: 0`），长命令未完成时属正常 |
| JSON/日志源频繁回「休息中」 | 检查 `source.path` 是否存在（悬停 tooltip 有原因）、字段名/正则是否匹配、日志行是否已换行；也可调大或设 `0` 关闭超时 |
| 想锁死监控某个 Kimi 会话 | 把 `source.path` 填成该会话完整 `...\agents\main\wire.jsonl` |
| 双击 exe 又跳了一下但没开两只 | 这是单实例锁在工作：已有实例会被唤到前台，第二个进程自动退出 |
| 打包后图片缺失 | 确认 `dist` 旁边允许写入 `assets/`（首次启动会自动准备），或用 `--reprep` 重跑 |
