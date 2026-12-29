<p align="center">
  <img src="assets/promo/hero_banner.jpg" alt="Kimi 桌面宠物" width="100%">
</p>

<h1 align="center">Kimi Code Desktop Pet</h1>

<p align="center">
  <b>你的 AI 在干活，还是卡住了？看一眼就知道。</b><br>
  不编进度，不报假动作。她只告诉你 Kimi 真正在做什么。
</p>

<p align="center">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="PySide6" src="https://img.shields.io/badge/UI-PySide6-41CD52?logo=qt&logoColor=white">
  <img alt="Platform" src="https://img.shields.io/badge/Platform-Windows%2010%20%2F%2011-0078D4?logo=windows&logoColor=white">
  <img alt="Packaging" src="https://img.shields.io/badge/Packaging-PyInstaller%20单文件-orange">
</p>

---

## 为什么做这只桌宠？

用 AI 编程工具时，最烦两件事：**满屏百分比进度条**，和工具卡在那里却一直假装「正在努力」。

这只银白卷发小女仆不看百分比、不要 Live2D，只做一件事：**读取 Kimi Code 在本机产生的真实事件与接口数据**，把模型当前在干什么，诚实地摆在桌面上——

- 她读日志，**绝不编一句看似合理的步骤**；数据源没写具体动作，就坦白显示「正在工作（未提供具体步骤）」；
- 收到真实的 `turn.ended (completed)` 才开心跳两下喊「完成啦！」；
- 遇到 Kimi 弹出工具授权请求时，她换成抱臂立绘、亮红胶囊、顶着「我没权限」气泡等你点授权；
- 所有数据都在本机流转，不上传文件、不读账号凭证、不需要管理员权限。

## 四种状态 · 真实联动

<p align="center">
  <img src="assets/promo/states_showcase.png" alt="四种状态真实联动" width="100%">
</p>

| 休息中 | 工作中 | 已完成 | 需要授权 |
| :---: | :---: | :---: | :---: |
| <img src="assets/promo/state_idle.png" width="190"> | <img src="assets/promo/state_running.png" width="190"> | <img src="assets/promo/state_success.png" width="190"> | <img src="assets/promo/state_permission.png" width="190"> |

## 模型、思考强度与上下文圆环

<p align="center">
  <img src="assets/promo/feature_details.png" alt="模型标签与上下文圆环" width="100%">
</p>

---

## 快速开始

### 方式一：直接用单文件 exe（推荐普通用户）

1. 在仓库 **Releases** 下载打包好的 `桌面宠物.exe`（也可以自己按下方命令打包）。
2. 双击运行，默认自动连接本机 Kimi Code 最近活跃的 `wire.jsonl` 事件流。
3. 不需要安装 Python，也不需要管理员权限。

### 方式二：源码运行（开发者）

```bat
REM 1. 创建 Python 3.11 虚拟环境（3.12+ 亦可）
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt

REM 2. 从脱敏示例创建本地配置（config.json 不纳入 Git）
copy config.example.json config.json

REM 3. 启动（默认真实 Kimi 监控）
.venv\Scripts\python.exe -m pet --config config.json

REM 4. 或直接双击 run.bat / run_demo.bat
```

### 演示模式（不依赖 Kimi 也能试玩全部状态）

```bat
REM 自动循环演示全部状态（卡片右上角有醒目的「演示」徽标）
python -m pet --demo

REM 直接预览「需要授权」：红色胶囊 + 抱臂立绘 + 「我没权限」
python -m pet --demo --demo-phase permission
```

也可以运行中右键 →「单独测试状态」一键预览授权、出错或休息状态，取消勾选「演示模式」立即回到真实监控。

---

## 安卓蓝牙互联（接收测试版）

配套安卓工程在 `android/`，APK 构建产物为 `android/app/build/outputs/apk/debug/app-debug.apk`。安装后打开 **Live link**（主页中文标题为“双端互联”），授予“附近的设备”和通知权限。首次使用先在手机端点击“配对电脑”生成 6 位配对码，再在桌宠右键菜单选择“配对新手机”并输入该码；双端保存本应用专用授权凭证，之后自动重连，不依赖 Windows / Android 系统绑定。电脑端 `config.json` 的 `phone.enabled` 需为 `true`，`phone.require_paired` 默认为 `true`。

电脑协议同步五种 Agent 状态与上下文用量；手机 App 加上“等待数据”和“断连”，共呈现 **7 种通知状态**。Android 16 及更高版本使用 `Notification.ProgressStyle` 与 Live Updates 晋级接口显示同一条常驻实时通知，其中 6 种状态请求状态栏实时胶囊；完成、需要权限和错误通过高重要性渠道主动震动弹出，不额外生成第二条通知。上下文占用按 0–24% 绿色、25–49% 蓝色、50–74% 黄色、75–100% 红色显示，权限和错误固定红色，休息与断连固定灰色。旧版安卓使用系统普通进度条。`工作中` 只发送 `running` 和上下文数据，具体操作步骤与路径不会进入蓝牙数据包；其他状态可附带简短完成、授权或错误信息。数据使用自定义 BLE GATT 服务和 20 字节内的小分包，手机端重组后显示。

<p align="center">
  <img src="assets/promo/android_notification_progressstyle.png" alt="Live link 安卓实时通知：7 种状态与 4 档上下文变色" width="100%">
</p>

```json
"phone": {
  "enabled": true,
  "device_name": "",
  "context_interval_ms": 0,
  "context_min_delta_pct": 1,
  "idle_context_interval_ms": 0,
  "idle_context_min_delta_pct": 1
}
```

`device_name` 默认为空，按广播中的服务 UUID 自动识别；只有存在多个接收端时才需要填写设备名。安卓源码可用 Android Studio 打开，或在配置好 JDK 17 / Android SDK 后运行 `gradlew.bat :app:assembleDebug`。

---

## 交互速查

| 操作 | 效果 |
| --- | --- |
| 左键按住人物或卡片拖动 | 移动位置，松手自动记忆位置 |
| 鼠标滚轮 | 50%～200% 缩放，自动记忆大小 |
| **双击左键** | **显示 / 隐藏人物立绘**（只留卡片；不会变成找不到的空窗口） |
| 单击人物身体 | 轻微回弹跳一下的摸头反馈 |
| **右键菜单** | 显隐人物 / 显隐状态面板、**手动休息模式（新任务自动恢复）**、置顶开关、开始/暂停动画、演示模式、状态测试、退出 |
| 悬停卡片 / 标签 / 圆环 | 显示完整动作文本、完整路径、模型 ID、精确上下文 token 数 |
| 关闭窗口 / Alt+F4 | 只最小化到系统托盘，不退出（右键「退出」才结束进程） |
| 锁屏后重新解锁 | 立即拉取最新真实状态并恢复窗口分层显示 |

其他细节：**单实例锁**（重复双击不会开出第二只）、切换立绘 0.22 秒淡入淡出、非人物空白区域鼠标穿透不挡桌面。

---

## 状态数据来源（绝不造假）

数据读取层全部实现 `StatusProvider` 接口（`pet/providers/base.py`），与 UI 分离、每 2 秒轮询一次；轮询在后台单线程执行，慢速接口不会阻塞 UI，重复轮询会自动合并。支持四种来源：

1. **`kimi_wire`（默认）**：增量读取 Kimi Code 真实事件流 `~/.kimi-code/sessions/*/*/agents/main/wire.jsonl`（只读新增字节、自动处理半行/截断/轮替），动作来自真实 `tool.call` 的 `name` 与 `args`；模型与上下文来自本机 Kimi Code 内置的 **`http://127.0.0.1`** 回环接口（与右侧上下文统计面板同源）；授权状态来自 `/interactions` 里真实的 `kind == "approval"` 待处理项。
2. **`json`（本地 JSON 文件）**：配置文件路径、四个字段名、点号嵌套路径和中文/自定义 `state_map` 状态映射表。
3. **`log`（文本日志）**：增量 tail + 可配置正则规则提取动作与状态，严格不消费未写完的半行。
4. **`bridge`（本地桥接）**：附赠 `tools/bridge_server.py`（仅监听 `127.0.0.1`），供无公开接口的网页通过浏览器脚本本地 POST 真实状态，无需 OCR。

完整字段映射、正则写法、超时与手动休息规则见 **[docs/CONFIG.md](docs/CONFIG.md)**。

```json
{
  "source": {
    "type": "json",
    "path": "D:/my_task/status.json",
    "state_field": "status",
    "action_field": "current_step",
    "detail_field": "error_message",
    "updated_at_field": "updated_at",
    "state_map": { "空闲": "idle", "执行中": "running", "搞定": "success", "异常": "error" }
  }
}
```

---

## 立绘抠图与打包

### 抠图预处理（默认离线，不上传任何图片）

```bat
python tools/prepare_image.py --method floodfill --icon assets/app.ico
```

- 默认使用纯本地边缘连通泛洪（保护白色头发与头饰内部，清理灰影与杂点、去白边、透明裁剪）；自带透明通道的立绘直接保留原 alpha 裁切。也支持可选 `rembg`（`requirements-rembg.txt`，同样本地推理）。
- 软件启动时会自动检查并补全默认 / 工作中 / 休息 / 授权四张立绘。

### 打包单文件 exe

```bat
py -3.11 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe tools\prepare_image.py --method floodfill --icon assets\app.ico
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean DesktopPet.spec
REM 产物在 dist\DesktopPet.exe
```

也可以直接双击 `build_exe.bat` 一键打包。运行测试：

```bat
python -m unittest discover -s tests -v
```

---

## 项目结构与宣传图再生成

```text
├── assets/                  # 角色原图、处理后的四张透明立绘、图标与宣传图
│   └── promo/               # GitHub 横幅、四状态图、细节图及单状态卡片图
├── pet/                     # 核心代码
│   ├── main.py              # 入口、单实例锁、参数解析
│   ├── window.py            # 无边框透明置顶窗口、动画、穿透、锁屏恢复
│   ├── card.py              # 状态卡片绘制（无进度条）
│   ├── image_prep.py        # 离线抠图与多立绘准备
│   ├── runtime_info.py      # 本地回环 HTTP 接口读取（仅 127.0.0.1）
│   ├── ws_client.py         # 纯标准库 WebSocket 实时模型/思考强度/上下文推送
│   ├── phone_link.py        # 安卓 BLE 状态发送、分包、节流与自动重连
│   └── providers/           # StatusProvider 接口及四种数据源实现
├── android/                 # 原生 Kotlin 安卓端（GATT Server、状态页与 ProgressStyle 通知）
├── tools/                   # 抠图脚本、本地 HTTP 桥接、宣传图生成脚本
├── tests/                   # 39 项单元测试
├── DesktopPet.spec          # PyInstaller 配置
└── config.example.json      # 脱敏配置示例；本地 config.json 不纳入 Git
```

重新生成仓库里的 4 张宣传图与单状态渲染图（直接渲染真实 `PetWindow` 并排版）：

```bat
python tools/make_promo.py
```

---

## 隐私与安全

- **不需要管理员权限**：全部为普通用户级运行与配置读写。
- **不上传本地文件或账号凭证**：不读取 `.kimi-code\credentials`；本地接口令牌 `server.token` 只会出现在发往严格校验过的回环地址（`127.0.0.1` / `localhost`）的请求头里，用于本机接口鉴权，不发送到任何外部服务器。
- **抠图默认零联网**：内置算法完全本地完成（可选的 rembg 也仅在本地推理）。

## 角色立绘与授权说明

本项目的代码与角色立绘需分开看待：代码可自由学习与二次开发；**角色立绘（银白发、女仆头饰、星月与音符元素、K 字元素）来自角色提供方/原作者，请勿在未确认授权前将立绘素材单独用于商业用途**。如果你 fork 后想发布自己的公开角色形象，替换 `assets/` 下的源图并运行 `tools/prepare_image.py` 即可。
