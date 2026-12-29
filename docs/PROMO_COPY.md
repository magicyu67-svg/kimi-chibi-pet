# Kimi 桌面宠物 · 宣传文案与配图指南

本文件包含 GitHub 仓库信息、Release 发布文案和适合不同社区发布的宣传稿。配图全部使用脚本排版的真实立绘与真实窗口渲染卡片，不含桌面隐私信息，可放心直接发布。

配图位置：`assets/promo/`，发布时使用仓库内的配图文件。

---

## 一、GitHub 仓库页设置

### 1. 仓库名称建议（任选一个）

- `kimi-chibi-pet`（推荐，简短好记，带 Kimi 标识）
- `kimi-code-desktop-pet`
- `k-chan-desktop-pet`

### 2. About 简介（复制到 GitHub 仓库右上角 About）

中文（带英文关键词，利于搜索）：

> 不编进度、不报假动作的 Kimi Code 桌面宠物。读取本机真实事件，把 Agent 的工作 / 完成 / 需授权 / 错误状态与上下文用量显示在桌面立绘上，并经蓝牙同步到安卓手机的 Android 16+ 常驻实时通知。

英文（可选，替代或混合）：

> An honest desktop pet for Kimi Code: reads real local events only — never fakes progress. Shows agent status and context usage on your desktop, and mirrors it to an Android 16+ Live Update notification over BLE.

### 3. Topics 标签（复制到 About 右侧齿轮 → Topics）

```
desktop-pet, kimi-code, ai-agent, python, pyside6, pyinstaller, windows, desktop-widget, kotlin, android, android-live-updates, android-notifications, bluetooth-low-energy, live-updates, local-first
```

### 4. Social Preview 社交分享封面（重要，效果拉满）

在 GitHub 仓库 **Settings → General → Social preview → Upload an image** 上传：

- 文件：`assets/promo/github_social_preview.png`（已按 GitHub 官方推荐尺寸 **1280×640** 制作）

上传后，别人把链接粘贴到微信、微博、V2EX、X/Twitter、Discord 时，预览大图就是这张横幅。

### 6. README、Release 与发帖配图

- README 顶部：`hero_banner.jpg`，对应「你的 AI 在干活，还是卡住了？看一眼就知道」。
- README 四状态：`states_showcase.png` 与四张单状态图。
- README 安卓互联、Release 或手机功能介绍：`assets/promo/android_notification_progressstyle.png`，展示 7 种通知状态与 4 档上下文变色。
- 发帖或 Release 短文案建议使用 1～2 张：`hero_banner.jpg` 抓眼球，`android_notification_progressstyle.png` 展示手机端能力；四状态图可作为后续配图。

### 5. Releases 发布文案（可直接粘贴）

**Release 标题**：`v1.0.0-beta · Kimi 桌面宠物首个公开测试版`

**发布设置**：标签 `v1.0.0-beta`，勾选 **Set as a pre-release（预发布版本）**（当前为 Beta 测试版，稳定版后再发正式 v1.0.0）。

**Release 正文**：

```markdown
第一只「不假装努力」的 Kimi 桌面小女仆上线，现在 Agent 状态也能跟着你到手机。

## 下载
- `DesktopPet.exe`：Windows 10/11 直接双击运行，无需安装 Python，无需管理员权限（单文件内置运行时）。
- `live-link.apk`：配套 Android App，通过 BLE 接收同一份真实状态。

## 亮点
- 真实读取 Kimi Code 本地事件流 `wire.jsonl` 与回环 HTTP/WebSocket：休息、工作、完成、授权与错误都来自真实事件，不编造进度或操作步骤。
- 模型名称、思考强度和上下文占用与本机接口同源；收到真实完成事件才展示完成反馈。
- 配套 Live link 在 Android 16+ 使用 `Notification.ProgressStyle` 常驻实时通知：5 种 Agent 状态加等待与断连共 7 种通知状态，4 段进度条按上下文占用绿 → 蓝 → 黄 → 红变色。
- 完成、需要权限和错误通过高重要性渠道震动弹出；除等待数据外，其余状态可请求状态栏实时胶囊。
- 6 位配对码完成手机配对，凭证只保存在双端本地，之后自动重连。
- `running` 状态的数据包只包含状态和上下文用量，不包含操作步骤或文件路径。
- 透明空白鼠标穿透、滚轮缩放记忆、双击隐藏人物、单实例防多开，另支持 `--demo` 演示模式。

## 其他数据源
除了默认连接 Kimi Code，也支持配置本地 JSON 状态文件和文本日志，附本地 HTTP 桥接脚本供网页状态接入。

## 隐私说明
本地接口令牌只用于本机回环接口鉴权；电脑与手机之间使用点对点 BLE，程序本身无遥测和文件上传。
```

---

## 二、社区宣传文案

### A. 技术社区正式向（适合 V2EX / 掘金 / 知乎 / Linux.do / SegmentFault）

**标题建议**：
- 做了一个不编进度、不报假动作的 Kimi Code 桌面宠物（Python + PySide6）
- 受够了百分比进度条和「假装在忙」，我写了个只读真实日志的 Kimi 桌面小女仆

**正文**：

用 Kimi Code 写代码这段时间，我遇到两个挺烦的小问题：一个是很多进度工具喜欢显示百分比进度条，但 AI 干活根本不是线性的；另一个是模型一思考或者跑长命令，工具卡在那儿，界面还在假装「正在努力」。于是我干脆写了一个 Windows 桌面宠物——一个银白卷发、女仆头饰的小女仆，只说她从真实数据里看到的。

她的工作方式很简单粗暴：**绝不编一句话**。数据源只给 running 没给具体动作，她就老实写「正在工作（未提供具体步骤）」；收到真实的 `turn.ended` 完成事件，她才轻跳两下弹个「完成啦！」气泡。最有意思的是「需要授权」状态：当 Kimi 弹出工具授权请求时（读取本地内置接口里的真实 approval 待处理项），她会立刻换成抱臂嘟嘴立绘、亮红色「需要授权」胶囊，头顶冒出一句「我没权限」的气泡，等你去 Kimi 里批准或拒绝后，她自己再切回工作中。

其他细节也都尽量往实用做：
- 卡片上实时显示模型名和思考强度（跟随底部选择器变化），还有一个和 Kimi 右侧上下文统计面板同源的数据圆环：占用不到一半绿、一半到八成正黄、超八成红，鼠标悬停能看到具体 token 数；
- 无边框全透明置顶，角色周围的透明像素鼠标点击直接穿透到桌面，不挡操作；滚轮缩放、位置和大小自动记忆、双击藏人只留卡片、单击她还会回弹一下；
- 只支持本地读取：除了默认接 Kimi Code，也支持自己配置 JSON 状态文件（字段和状态映射都能配）和正则增量日志，甚至提供了一个只监听本机的 HTTP 桥脚本方便接别的程序；
- 打包成了单文件 exe，不用装 Python 也不用管理员权限。抠图也是本地脚本做的，不联网不上传图片。

技术栈是 Python 3.11 + PySide6，打包用 PyInstaller，数据层单独抽象了 `StatusProvider` 接口和 UI 解耦。仓库里放了完整源码、单元测试和一键打包脚本。

欢迎试用和提 Issue，觉得有意思的话点个 Star 就很开心。

**建议配图顺序**：首图 `hero_banner.jpg` → 四状态图 `states_showcase.png` → 模型与上下文细节图 `feature_details.png`。

---

### B. 轻松活泼向（适合小红书 / B站动态 / 酷安 / QQ空间）

**文案 1（主打陪伴感与互动细节）**：

给桌面请了一个银白卷发的小女仆，专门盯着我写代码。
她特别实诚，从来不喊空话：我休息不干活的时候她趴在云朵上睡觉吐泡泡；Kimi 在干活的时候她就坐到电脑前敲键盘，旁边还飘着音符和星星；任务真做完了才开心跳起来喊「完成啦！」。
最戳我的是要我授权的时候——Kimi 弹权限确认，她直接抱臂嘟嘴，头上飘着三个字：我没权限。
她不会喊进度百分比，也不会假装在忙。想知道我现在的模型和思考强度、上下文快没快满，看一眼她脚下的小卡片就行：占用不高是绿圈，过半变黄，快满了变红，鼠标放上去还能看到精确的数字。
她平时安安静静待机，鼠标可以从她旁边的透明空气里穿过去点桌面，完全不妨碍操作；双击她还会害羞地藏起来只留一张小卡片，点一下她的小裙子还会轻轻弹一下。

**文案 2（短一点，适合图文 6～9 宫格）**：

桌面宠物也能这么诚实吗？不画进度条、不编「正在努力」，只读真实的运行日志。
做完了喊完成啦，要权限就抱臂说「我没权限」，没事干就趴云朵睡觉。连模型名和思考强度都跟着软件左下角的选择器实时变，上下文快满了小圆环还会变黄变红。
Python 写的开源小工具，单文件直接双击就能跑。

**建议配图**：`hero_banner.jpg` 放第一张当封面，后面依次放 `states_showcase.png`、`state_running.png` / `state_permission.png`（单张透明底卡片图，很可爱适合宫格拼图）、`feature_details.png`。

---

### C. 一句话短文案（适合微博 / 动态 / 群安利）

1. 写了个「不说谎」的桌面宠物：Kimi 真做完才喊完成啦，要你授权就抱臂喊我没权限，模型和思考强度实时显示，上下文快满圆环还会变红，单文件 exe 直接跑。
2. 厌倦了进度条和假装努力的动画，我做了个只读真实事件流的 Python 桌面宠物，空闲趴云睡觉，干活去电脑前敲键盘，全程本地不联网上传。
3. 开源一只小女仆桌宠：支持 Kimi Code 原生联动，也能接自己的 JSON 状态或日志正则，鼠标穿透桌面、双击藏人、单文件免安装。

---

## 三、发布前 30 秒检查清单

1. 将已验证的 `DesktopPet.exe` 上传到 Release，并在发布说明中提供文件版本与 SHA-256 校验值。
2. 上传仓库代码前，在仓库根目录执行 `git status --short`，确认 `config.json`、日志、窗口状态和构建产物未被跟踪。使用 `git add` 明确选择要提交的源码、资源和文档，再执行提交与推送；不要执行不加选择的全量暂存。
3. 上传后在仓库 **Settings → Social preview** 设置社交预览图（用 `github_social_preview.png`）。
4. 角色形象是定制角色（带 K 字元素等），公开仓库发布前确认立绘在公开平台展示没有问题；文案末尾已附角色版权归属提醒。
