<p align="center">
  <img src="easydict_win/resources/easydict.png" height="128">
</p>

<h1 align="center">Easydict for Windows</h1>

<p align="center">简洁优雅的查词翻译工具 —— <a href="https://github.com/tisfeng/Easydict">tisfeng/Easydict</a>（macOS）的 Windows 实现</p>

---

> **English**: a Windows implementation of the macOS translator/dictionary app Easydict. The interface is
> available in English (*Settings → General → Interface language*; it follows the system language by default).
> This README is in Chinese.

Easydict for Windows 用 **Python + PySide6 (Qt 6)** 从零实现，复刻了 macOS 版 Easydict 的核心体验：
开箱即用、自动识别语言，支持**输入翻译、划词翻译、截图 OCR 翻译**，可同时查询多个翻译服务并逐个显示结果。

## 功能

| 功能 | 默认快捷键 | 说明 |
| --- | --- | --- |
| 输入翻译 | `Ctrl + Alt + E` | 呼出窗口，输入文字后按 `Enter` 翻译（`Shift + Enter` 换行） |
| 划词翻译（快捷键） | `Ctrl + Alt + D` | 选中任意程序中的文字后按快捷键翻译 |
| 鼠标划词 | — | 用鼠标拖选或双击选中文字后，旁边出现查询图标，鼠标悬停即可查询 |
| 截图翻译 | `Ctrl + Alt + S` | 框选屏幕区域，OCR 识别后翻译 |
| 静默截图 OCR | `Ctrl + Alt + Shift + S` | 框选区域，识别的文字直接复制到剪贴板 |
| 显示 / 隐藏窗口 | `Ctrl + Alt + F` | |
| 翻译剪贴板 | 未设置 | 可在设置中指定；剪贴板里是图片（截图、复制的图片或图片文件）时自动 OCR 后翻译 |

- 🚀 自动识别语言（离线识别 + 服务端识别纠正），**第一语言 ↔ 第二语言**自动切换目标语言
- 📚 单词查询显示**音标、发音、词性释义、词形变化、考试标签**（有道词典，免费）
- 🤖 大模型翻译**流式输出**；单词可使用“词典模式”给出音标、释义和例句
- 🔊 发音：有道在线真人发音（英文）+ Windows 系统语音（其他语言）
- 📸 OCR：内置离线的 **RapidOCR**（原生 RapidOCRLite 引擎 + PaddleOCR PP-OCRv6 模型，中文、中英混排和日文识别准确，无需联网，空闲 5 分钟自动释放模型内存），韩文、俄文等其他语言自动改用 Windows 系统 OCR；自动把排版换行的文字**合并成段落**
- 🌓 浅色 / 深色主题（跟随系统），多显示器、高 DPI
- 🕘 **查询历史与收藏**：自动记录查过的内容（只保存在本机），可搜索、收藏、重新查询、导出 CSV，也可以在设置中关闭
- 📌 窗口可固定；结果卡片可折叠（折叠状态会记住），折叠的服务不自动查询、展开时再查（节省付费 AI 费用）；服务可拖动排序
- 🧾 AI 结果按 Markdown 渲染；单个服务失败可单独重试；窗口高度随结果自动伸缩；Windows 11 原生圆角与阴影
- 🔒 划词优先通过 Windows 界面自动化接口（UI Automation）直接读取选中文字，不动剪贴板；程序不支持时才模拟 `Ctrl+C`，取词后自动**恢复剪贴板原有内容**（包括图片、文件等格式）
- 🌐 界面语言：简体中文 / English（*设置 → 通用 → 界面语言*，默认跟随系统）
- 开机自启、单实例、托盘菜单、命令行调用

### 支持的服务

| 服务 | 类型 | 需要配置 |
| --- | --- | --- |
| 有道词典 | 词典（英↔中 单词/短语） | 无需配置 |
| Google 翻译 | 翻译 | 无需配置（中国大陆需代理或镜像域名；也可填 Cloud Translation API Key） |
| DeepL | 翻译 | Auth Key（`:fx` 结尾自动用免费版）或 DeepLX 地址 |
| OpenAI | AI | API Key（默认 `gpt-6-luna`，可改 API 地址 / 模型 / 推理强度） |
| Claude | AI | API Key（默认 `claude-haiku-5-5`，可选 Sonnet / Opus） |
| Gemini | AI | API Key（默认 `gemini-3.5-flash-lite`） |
| DeepSeek | AI | API Key（默认 `deepseek-flash`，可开启深度思考） |
| Ollama | AI（本地） | 无需 Key，需本地运行 Ollama |
| 自定义 OpenAI 兼容 | AI | API 地址 + 模型（Groq、智谱、硅基流动、LM Studio、OneAPI 等）；可添加多个，内置常见服务商的地址预设 |
| 微软翻译 (Azure) | 翻译 | 资源密钥 + 区域 |
| 百度翻译 | 翻译 | APP ID + 密钥 |
| 腾讯翻译君 | 翻译 | SecretId + SecretKey |
| 彩云小译 | 翻译 | Token |
| 小牛翻译 | 翻译 | API Key |
| 有道翻译 | 翻译 | 应用 ID + 应用密钥 |

默认只启用「有道词典」和「Google 翻译」。在 **设置 → 服务** 中勾选启用、拖动排序、填写 Key，并可点「测试」验证配置。

## 安装

### 下载

从 [Releases](../../releases) 或 [Actions](../../actions) 的构建产物下载：

- `Easydict-x.y.z-setup.exe`：安装版（安装到当前用户，无需管理员权限）
- `Easydict-x.y.z-win-x64-portable.zip`：便携版，解压后运行 `Easydict.exe`

系统要求：Windows 10 1809+ / Windows 11（x64）。各版本的变化见 [更新日志](CHANGELOG.md)。

### 从源码运行

```powershell
git clone https://github.com/farshore9212/EasyDict.git
cd EasyDict
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python scripts/fetch_ocr_assets.py   # 下载离线 RapidOCRLite 引擎与 PP-OCRv6 模型（可选；不下载则用 Windows OCR）
python -m easydict_win
```

Python 3.10+。发布版安装包和便携版已内置离线 OCR 文件，开箱即用。

## 窗口内快捷键

查询窗口激活时可用（对齐 macOS 版，Cmd 换成 Ctrl）：

| 快捷键 | 作用 | 快捷键 | 作用 |
| --- | --- | --- | --- |
| `Enter` / `Shift+Enter` | 查询 / 换行 | `Ctrl+R` | 重新查询 |
| `Ctrl+K` | 清空输入 | `Ctrl+Shift+K` | 清空输入和结果 |
| `Ctrl+Shift+C` | 复制查询文字 | `Ctrl+Shift+J` | 复制第一个结果 |
| `Ctrl+I` | 聚焦输入框 | `Ctrl+S` | 朗读查询文字 |
| `Ctrl+T` | 交换语言 | `Ctrl+P` | 固定 / 取消固定 |
| `Ctrl+W` / `Esc` | 隐藏窗口 | `Ctrl+=` / `Ctrl+-` | 增大 / 减小字号 |
| `Ctrl+D` | 收藏 / 取消收藏当前查询 | `Ctrl+H` | 打开查询历史 |
| `Ctrl+Enter` | 用 Google 搜索输入内容 | `Ctrl+,` | 打开设置 |

## 使用提示

- **截图识别（OCR）**：默认的“自动”引擎在第一、第二语言为中文、英文、日文或常见西欧语言时使用内置的
  RapidOCR（离线，模型随程序安装，不依赖 Windows 语言包）；韩文、俄文、阿拉伯文等它不支持的语言改用
  Windows 系统 OCR，后者需要在 *设置 → 时间和语言 → 语言和区域* 中安装对应语言的“光学字符识别”组件。
  *设置 → 通用* 里也可以固定使用其中一种引擎；“OCR 语言”只对 Windows 系统 OCR 生效。
- **默认快捷键**：macOS 版用 `⌥ + A/S/D`，但在 Windows 上 `Alt + 字母` 会抢占菜单和常用快捷键（如浏览器 `Alt+D`、微信截图 `Alt+A`），
  因此默认改为 `Ctrl + Alt + 字母`。使用德语/波兰语等键盘布局时 `Ctrl+Alt` 等同于 `AltGr`（如 `AltGr+E` 输入 €），请按需修改。
- **快捷键冲突**：若某个快捷键已被其他程序占用，启动时会在托盘气泡中提示，可在 *设置 → 快捷键* 中修改。
- **代理**：默认使用系统代理（IE/系统代理设置或 `HTTPS_PROXY` 环境变量）；也可在 *设置 → 通用 → 网络代理* 中指定。
  运行中开关系统代理会自动生效；本机服务（Ollama、LM Studio、DeepLX 等）始终直连。
- **以管理员身份运行的程序**：Windows 不允许普通权限的程序向高权限窗口发送按键，因此在“以管理员身份运行”的程序里划词取不到文字。
  需要时可同样以管理员身份运行 Easydict，或改用截图翻译。
- **隐私**：日志文件不记录查询内容和请求地址（除非用 `--verbose` 启动排查问题）；查询内容只会发送给你启用的服务
  （朗读英文时默认使用有道在线发音，可在设置里改为“仅系统语音”）。查询历史保存在本机的
  `%APPDATA%\Easydict\history.db`（SQLite），可在历史窗口中清空，或在 *设置 → 通用* 中关闭记录。
- **鼠标划词**：仅在拖选/双击后显示图标，不会自动读取剪贴板；鼠标悬停（或点击）图标时才取词。
  可在托盘菜单中一键开关。鼠标动作通过 Raw Input 读取，不安装鼠标钩子，不会拖慢光标。
- **模型名称**：各家模型更新很快，设置里的“模型”可以直接输入任意名称；默认值按官方文档核对（Claude 为 2026 年 12 月，其余为 2026 年 11 月）。
- **命令行**：
  ```powershell
  Easydict.exe --text "hello world"   # 翻译文字（若已在运行，则交给运行中的实例）
  Easydict.exe --ocr                  # 截图翻译
  Easydict.exe --background           # 启动到托盘
  Easydict.exe --selftest report.json # 自检：快捷键、鼠标输入、剪贴板、OCR、语音等
  ```
- 配置文件：`%APPDATA%\Easydict\config.json`；日志：`%APPDATA%\Easydict\logs\easydict.log`
  （程序崩溃时的调用栈在同一目录的 `crash.log`，下次启动时并入日志）。
  API Key 等密钥用 Windows 数据保护接口（DPAPI）加密后保存，只有当前 Windows 用户能解密；
  把配置文件复制到其他电脑或其他用户下时，密钥需要重新填写（其余设置照常可用）。

## 开发

```powershell
pip install -r requirements.txt -r requirements-dev.txt   # 加 -c constraints.txt 可安装与发布版完全相同的依赖版本
python scripts/fetch_ocr_assets.py        # 下载离线 RapidOCRLite 引擎与 PP-OCRv6 模型（打包前必需）
python -m pytest -q                       # 单元测试（Linux 上设置 QT_QPA_PLATFORM=offscreen）
ruff check easydict_win tests scripts      # lint
mypy easydict_win                          # 类型检查（在其他系统上加 --platform win32 检查 Windows 专用代码）
pyinstaller --noconfirm easydict.spec     # 打包 -> dist\Easydict\Easydict.exe
python scripts/check_bundle.py dist\Easydict   # 检查打包结果的 DLL 依赖是否完整
iscc installer.iss                        # 安装包（需要 Inno Setup 6）
python scripts/make_icon.py               # 重新生成图标
```

GitHub Actions（`.github/workflows/ci.yml`）先在 Linux 上跑 lint、类型检查和单元测试（约 1 分钟），
通过后在 `windows-latest` 上运行自检、模拟真实键鼠操作的端到端测试（`scripts/e2e_windows.py`）、打包与打包后 exe 自检，
并产出便携版 zip 与安装包（附带 `requirements-frozen.txt`，记录该次构建所用依赖的确切版本）；
推送 `v*` 标签时自动发布 Release。版本号以 `easydict_win/__init__.py` 为准，发布时 `installer.iss` 里的默认值要同步修改。

### 项目结构

```
easydict_win/
├── startup.py          # 入口：命令行参数、单实例、日志初始化，然后启动 app.py
├── app.py              # 应用主体：托盘、快捷键、设置与各窗口的协调
├── capture.py          # 划词 / 剪贴板 / 截图 OCR 取得待翻译的文本
├── selection_popup.py  # 划词后出现的悬浮图标
├── logs.py             # 日志与崩溃日志
├── query.py            # 并发查询调度（asyncio），流式结果、语言重检测
├── net.py              # 网络线程、HTTP 客户端与代理
├── config.py           # 设置（JSON，密钥用 DPAPI 加密）
├── history.py          # 查询历史与收藏（SQLite）
├── i18n.py             # 界面语言：tr() / N_()；英文对照表在 locale_en.py
├── languages.py        # 语言表与目标语言选择规则
├── langdetect.py       # 离线语言识别
├── selftest.py         # --selftest 自检
├── services/           # 各翻译服务（新增服务：继承 BaseService，注册到 services/__init__.py）
├── platform/           # Windows 集成（ctypes）
│   ├── hotkey.py       #   RegisterHotKey 全局快捷键
│   ├── selection.py    #   UI Automation 取词，退回模拟 Ctrl+C + 剪贴板备份/恢复
│   ├── mouse_hook.py   #   Raw Input 鼠标划词手势识别
│   ├── ocr.py          #   OCR 入口（引擎在 ocr_rapid.py / ocr_windows.py，段落合并在 text_layout.py）
│   └── autostart.py    #   开机自启
└── ui/                 # PySide6 界面
    ├── query_window.py #   查询窗口（窗口行为在 floating_window.py，语言栏在 language_bar.py）
    ├── result_card.py  #   结果卡片（正文与流式 Markdown 渲染在 result_view.py）
    └── settings_dialog.py  # 设置（各分页在 settings_general.py / settings_services.py）
```

#### 新增一个翻译服务

```python
from easydict_win.services.base import BaseService, ConfigField, QueryResult, araise_for_status

class MyService(BaseService):
    id = "my_service"
    name = "我的翻译"
    language_map = {"zh-Hans": "zh", "en": "en"}          # 内部语言代码 -> 服务语言代码
    config_fields = [ConfigField("api_key", "API Key", kind="secret", required=True)]

    async def aquery(self, req, ctx):
        resp = await ctx.http.post("https://example.com/translate", json={
            "q": req.text, "from": self.lang(req.source), "to": self.lang(req.target),
            "key": self.option("api_key")})
        await araise_for_status(resp)
        return QueryResult(self.id, translation=resp.json()["result"])
```

然后在 `services/__init__.py` 的 `SERVICE_CLASSES` 和 `config.py` 的 `DEFAULT_SERVICE_ORDER` 中加入即可。

## 与 macOS 版的差异 / 已知限制

- macOS 版的“苹果词典 / 苹果翻译 / 系统 TTS 声音选择 / PopClip / URL Scheme”等平台特性未移植；
  对应地提供了 Windows OCR、Windows 语音、命令行调用。
- Bing 网页翻译接口需要绕过其反滥用 token，本项目不使用，改为支持微软官方 Azure Translator API。
- 不支持 UI Automation 的程序只能靠模拟 `Ctrl+C` 取词。常见终端里没有选中文字时会跳过这一步，以免中断正在运行的命令；
  其他把 `Ctrl+C` 当作中断键的程序中请勿使用快捷键划词。

## 致谢与许可

- 本项目的功能设计与交互参考了 [tisfeng/Easydict](https://github.com/tisfeng/Easydict)，向原作者致谢。
  代码为针对 Windows 的独立实现（Python），未复用 macOS 版源码。
- 以 [GPL-3.0](LICENSE) 许可发布，与上游保持一致。
