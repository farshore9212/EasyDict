"""English UI strings, keyed by the Chinese source string (see i18n.py).

``tests/test_i18n.py`` fails when a string marked with ``tr()``/``N_()`` is missing here,
when an entry is no longer used, or when the placeholders of the two sides differ.
"""

from __future__ import annotations

EN: dict[str, str] = {
    # ---- tray menu and notifications (app.py)
    "输入翻译": "Input translate",
    "截图翻译": "Screenshot translate",
    "静默截图 OCR": "Silent screenshot OCR",
    "翻译剪贴板": "Translate clipboard",
    "查询历史…": "History…",
    "鼠标划词查询": "Query icon after mouse selection",
    "设置…": "Settings…",
    "退出": "Quit",
    "没有识别到文字": "No text was recognized",
    "、": ", ",
    "部分快捷键注册失败：\n": "Some hotkeys could not be registered:\n",
    "识别的文字已复制到剪贴板：\n": "Recognized text copied to the clipboard:\n",
    "{label}：{error}": "{label}: {error}",
    "文字识别失败：{result}": "Text recognition failed: {result}",
    "无法解密已保存的密钥（配置来自其他电脑或 Windows 用户？），请在设置中重新填写：{names}":
        "Saved keys could not be decrypted (was the config copied from another computer or Windows user?). "
        "Please enter them again in the settings: {names}",
    "界面语言将在重新启动 Easydict 后生效。": "The interface language changes after restarting Easydict.",
    # ---- hotkeys (platform/hotkey.py)
    "仅支持 Windows": "Windows only",
    "无效的快捷键：{e}": "Invalid hotkey: {e}",
    "{seq} 已被其他程序占用": "{seq} is already used by another program",
    "注册失败 (错误码 {err})": "Registration failed (error {err})",
    # ---- OCR (platform/ocr.py)
    "没有可用的 OCR 引擎。请运行 python scripts/fetch_ocr_assets.py 下载离线 RapidOCR 模型，或在 Windows 10/11 上安装 winrt 依赖":
        "No OCR engine available. Run python scripts/fetch_ocr_assets.py to fetch the offline RapidOCR models, or "
        "install the winrt packages on Windows 10/11",
    "Windows OCR 不可用：请在 设置→时间和语言→语言 中安装带“光学字符识别”的语言包":
        "Windows OCR is unavailable: add a language with “Optical character recognition” in "
        "Settings → Time & language → Language",
    "RapidOCR 不可用：请运行 python scripts/fetch_ocr_assets.py 下载离线模型":
        "RapidOCR is unavailable: run python scripts/fetch_ocr_assets.py to fetch the offline models",
    "无法解码图片数据": "Could not decode image data",
    "{engine} 识别失败：{e}": "{engine} failed: {e}",
    # ---- queries (query.py, services/base.py)
    "代理设置无效：{e}": "Invalid proxy setting: {e}",
    "内部错误：{e!r}": "Internal error: {e!r}",
    "认证失败 (HTTP {status_code})，请检查 API Key。{detail}":
        "Authentication failed (HTTP {status_code}); check the API key. {detail}",
    "请求过于频繁 (HTTP 429)。{detail}": "Too many requests (HTTP 429). {detail}",
    "请求超时，请检查网络或代理设置": "The request timed out; check the network or proxy settings",
    "{name} 不支持该语言：{code}": "{name} does not support this language: {code}",
    "{name} 尚未配置，请在 设置 → 服务 中填写 API Key 等信息":
        "{name} is not configured; enter its API key etc. in Settings → Services",
    "{name} 不支持此语言组合": "{name} does not support this language pair",
    "{name} 不支持自动检测语言": "{name} cannot detect the language automatically",
    "网络错误：{e}": "Network error: {e}",
    "解析返回结果失败：{e!r}": "Could not parse the response: {e!r}",
    # ---- custom service presets (services/__init__.py)
    "硅基流动 SiliconFlow": "SiliconFlow",
    "智谱 AI": "Zhipu AI",
    "阿里云百炼（通义千问）": "Alibaba Cloud Bailian (Qwen)",
    "火山方舟（豆包）": "Volcengine Ark (Doubao)",
    "LM Studio（本地）": "LM Studio (local)",
    # ---- Azure
    "微软翻译 (Azure)": "Microsoft Translator (Azure)",
    "Azure AI Translator，需要资源密钥与区域。": "Azure AI Translator; needs a resource key and region.",
    "资源密钥": "Resource key",
    "区域": "Region",
    "终结点": "Endpoint",
    "区域资源（如 eastasia）必填；全局（Global）资源留空":
        "Required for regional resources (e.g. eastasia); leave empty for a Global resource",
    # ---- Baidu
    "请求超时": "Request timed out",
    "系统错误": "System error",
    "未授权用户，请检查 APP ID": "Unauthorized user; check the APP ID",
    "必填参数为空": "A required parameter is empty",
    "签名错误，请检查密钥": "Invalid signature; check the secret key",
    "访问频率受限": "Rate limited",
    "账户余额不足": "Insufficient account balance",
    "不支持的语言方向": "Unsupported language direction",
    "服务已关闭": "The service is disabled",
    "认证未通过或未生效": "Verification failed or not yet effective",
    "百度翻译": "Baidu Translate",
    "百度翻译开放平台通用文本翻译 API。": "General text translation API of the Baidu Translate open platform.",
    "密钥": "Secret key",
    "百度翻译错误 {code}：{message}": "Baidu Translate error {code}: {message}",
    # ---- Caiyun
    "彩云小译": "Caiyun (LingoCloud)",
    "彩云小译 API，需要 Token（fanyi.caiyunapp.com）。": "Caiyun API; needs a token (fanyi.caiyunapp.com).",
    # ---- DeepL
    "官方 API（以 :fx 结尾的 Key 自动使用免费版端点），或填写 DeepLX 地址。":
        "Official API (keys ending in :fx use the free endpoint automatically), or a DeepLX address.",
    "自定义地址（可选）": "Custom address (optional)",
    "DeepLX 用户填写其完整地址，例如 http://127.0.0.1:1188/translate":
        "DeepLX users: the complete address, e.g. http://127.0.0.1:1188/translate",
    "DeepL 本月额度已用完 (HTTP 456)": "The DeepL quota for this month is used up (HTTP 456)",
    "DeepLX 返回错误：{message}": "DeepLX returned an error: {message}",
    # ---- Google
    "Google 翻译": "Google Translate",
    "免费可用；中国大陆需要代理，或填写可用的镜像域名。":
        "Free to use; in mainland China it needs a proxy or a working mirror host.",
    "域名": "Host",
    "Cloud Translation API Key（可选）": "Cloud Translation API key (optional)",
    "使用镜像时修改此项": "Change this to use a mirror",
    "填写后改用 Google Cloud 官方 API": "When set, the official Google Cloud API is used instead",
    "音标": "IPA",
    "Google 暂时拒绝了来自你网络的请求（HTTP {status}）。通常是代理或 VPN 节点的出口 IP 被 Google 判定为异常流量，"
    "一般过一段时间会恢复；也可以换一个节点、在设置中填写 Cloud Translation API Key，或启用其他翻译服务。":
        "Google is temporarily refusing requests from your network (HTTP {status}). Usually the public IP of "
        "your proxy or VPN node was flagged as unusual traffic; it normally recovers after a while. You can "
        "also switch nodes, enter a Cloud Translation API key in the settings, or enable other services.",
    # ---- LLM services
    "OpenAI Chat Completions 接口。": "OpenAI Chat Completions API.",
    "DeepSeek 开放平台（platform.deepseek.com）。": "DeepSeek open platform (platform.deepseek.com).",
    "本地运行的 Ollama 模型，无需 API Key。请先 `ollama pull` 对应模型。":
        "Models running locally in Ollama; no API key needed. `ollama pull` the model first.",
    "自定义 OpenAI 兼容": "Custom OpenAI-compatible",
    "任何兼容 OpenAI Chat Completions 的服务：Groq、智谱、硅基流动、LM Studio、OneAPI 等。可以添加多个（服务列表下方的“添加”）。":
        "Any service compatible with OpenAI Chat Completions: Groq, Zhipu, SiliconFlow, LM Studio, OneAPI, … "
        "You can add several (“Add” below the service list).",
    "Google Gemini API（aistudio.google.com 获取 Key）。": "Google Gemini API (get a key at aistudio.google.com).",
    "Anthropic Claude（console.anthropic.com 获取 API Key）。":
        "Anthropic Claude (get an API key at console.anthropic.com).",
    "单词使用词典模式（给出音标、释义和例句）":
        "Dictionary mode for single words",
    "推理强度": "Reasoning effort",
    "深度思考（更慢，适合难句和长文）": "Deep thinking (slower, for difficult text)",
    "推理强度（可选）": "Reasoning effort (optional)",
    "模型": "Model",
    "API 地址": "API address",
    "推理强度 (effort)": "Reasoning effort",
    "API 地址（可选）": "API address (optional)",
    "模型没有返回内容": "The model returned no content",
    "仅对推理模型（GPT-5 及之后、o 系列）生效；越低越快，翻译用 low 即可。default = 不发送该参数":
        "Only for reasoning models (GPT-5 and later, o-series); lower is faster, low is enough for translation. "
        "default = do not send the parameter",
    "模型名称，见服务商文档": "Model name, see the provider's documentation",
    "显示名称": "Display name",
    "留空则不发送 reasoning_effort 参数": "Leave empty to send no reasoning_effort parameter",
    "使用第三方中转时填写；留空使用官方地址": "For third-party relays; leave empty for the official address",
    "程序会自动拼接 /chat/completions": "/chat/completions is appended automatically",
    "缺少 anthropic 依赖，请 pip install anthropic": "The anthropic package is missing: pip install anthropic",
    "Claude 拒绝了此请求": "Claude declined this request",
    "认证失败，请检查 Claude API Key": "Authentication failed; check the Claude API key",
    "请求过于频繁 (HTTP 429)": "Too many requests (HTTP 429)",
    "Claude API 错误 {status_code}：{message}": "Claude API error {status_code}: {message}",
    "无法连接 Claude API：{e}": "Cannot connect to the Claude API: {e}",
    # ---- Niutrans / Tencent / Youdao
    "小牛翻译": "Niutrans",
    "小牛翻译开放平台 API Key（niutrans.com）。": "API key of the Niutrans open platform (niutrans.com).",
    "小牛翻译错误 {code}：{message}": "Niutrans error {code}: {message}",
    "腾讯翻译君": "Tencent Translate",
    "腾讯云机器翻译 TMT，需要 SecretId / SecretKey。": "Tencent Cloud Machine Translation (TMT); needs SecretId / SecretKey.",
    "地域": "Region",
    "腾讯翻译错误：{code} {message}": "Tencent Translate error: {code} {message}",
    "有道词典": "Youdao Dictionary",
    "免费，查询英文单词/短语和中文词语的释义、音标与发音。":
        "Free; meanings, phonetics and pronunciation of English words/phrases and Chinese words.",
    "有道翻译": "Youdao Translate",
    "有道智云官方 API，需要应用 ID 与密钥（ai.youdao.com）。":
        "Official Youdao AI Cloud API; needs an app ID and secret (ai.youdao.com).",
    "应用 ID": "App ID",
    "应用密钥": "App secret",
    "英": "UK",
    "美": "US",
    "有道翻译错误码 {code}": "Youdao Translate error code {code}",
    "拼音": "Pinyin",
    # ---- history window
    "原文": "Text",
    "结果": "Result",
    "语言": "Languages",
    "次数": "Count",
    "时间": "Time",
    "Easydict 查询历史": "Easydict History",
    "搜索原文或结果": "Search text or result",
    "只看收藏": "Favorites only",
    "重新查询": "Query again",
    "收藏 / 取消收藏": "Star / unstar",
    "删除": "Delete",
    "导出 CSV…": "Export CSV…",
    "清空…": "Clear…",
    "导出查询历史": "Export history",
    "清空查询历史": "Clear history",
    "删除全部历史记录？收藏的条目会保留。": "Delete the whole history? Favorites are kept.",
    "导出失败": "Export failed",
    "已导出 {n} 条到 {path}": "Exported {n} entries to {path}",
    "共 {total} 条": "{total} entries",
    "显示 {shown} / {total} 条": "Showing {shown} of {total} entries",
    # ---- popup, query window, result cards, screenshot
    "Easydict 查询": "Look up with Easydict",
    "清空输入": "Clear the input",
    "清空输入和结果": "Clear the input and results",
    "复制查询文字": "Copy the query text",
    "复制第一个结果": "Copy the first result",
    "聚焦输入框": "Focus the input box",
    "朗读查询文字": "Read the query text aloud",
    "交换源语言和目标语言": "Swap source and target language",
    "固定 / 取消固定窗口": "Pin / unpin the window",
    "收藏 / 取消收藏当前查询": "Star / unstar the current query",
    "打开查询历史": "Open the history",
    "隐藏窗口（也可按 Esc）": "Hide the window (or press Esc)",
    "增大字号": "Larger font",
    "减小字号": "Smaller font",
    "用 Google 搜索输入内容": "Search the input with Google",
    "输入文字，Enter 翻译，Shift+Enter 换行": "Type text, Enter to translate, Shift+Enter for a new line",
    "固定窗口（不自动隐藏）": "Pin the window (no auto-hide)",
    "查询历史 (Ctrl+H)": "History (Ctrl+H)",
    "设置": "Settings",
    "隐藏 (Esc)": "Hide (Esc)",
    "朗读输入": "Read the input aloud",
    "复制输入": "Copy the input",
    "收藏当前查询 (Ctrl+D)": "Star this query (Ctrl+D)",
    "清空": "Clear",
    "交换语言": "Swap languages",
    "识别为 ": "Detected ",
    "取消收藏 (Ctrl+D)": "Unstar (Ctrl+D)",
    "（没有启用适用的服务）": " (no enabled service applies)",
    "朗读": "Read aloud",
    "复制": "Copy",
    "在网页中查看": "Open in the browser",
    "重试": "Retry",
    "已折叠，展开后查询": "Collapsed; expand to query",
    "查询中…": "Querying…",
    "生成中…": "Generating…",
    "失败": "Failed",
    "没有查询到结果": "No result",
    "朗读（{label}）": "Read aloud ({label})",
    "拖动鼠标选择要识别的区域，Esc 或右键取消": "Drag to select the area to recognize; Esc or right-click cancels",
    # ---- settings dialog
    "划词翻译（翻译选中文本）": "Translate selection",
    "静默截图 OCR（结果复制到剪贴板）": "Silent OCR (copies the text)",
    "显示 / 隐藏窗口": "Show / hide the window",
    "翻译剪贴板内容": "Translate the clipboard",
    "自动": "Automatic",
    "测试": "Test",
    "测试中…": "Testing…",
    "Easydict 设置": "Easydict Settings",
    "通用": "General",
    "快捷键": "Hotkeys",
    "服务": "Services",
    "关于": "About",
    "取消": "Cancel",
    "保存": "Save",
    "第一语言": "First language",
    "第二语言": "Second language",
    "输入第一语言时翻译为第二语言，其他语言翻译为第一语言。":
        "Text in the first language is translated into the second; everything else into the first.",
    "界面语言": "Interface language",
    "更改界面语言后需要重新启动 Easydict。": "Restart Easydict after changing the interface language.",
    "外观": "Appearance",
    "字号": "Font size",
    "发音": "Pronunciation",
    "OCR 引擎": "OCR engine",
    "OCR 语言": "OCR language",
    "“自动”引擎：第一、第二语言是中文、英文、日文或常见西欧语言时用 RapidOCR，其他语言（如韩文、俄文）用 Windows 系统 OCR。"
    "OCR 语言只对 Windows 系统 OCR 生效，列出的是系统已安装识别组件的语言。":
        "“Automatic” uses RapidOCR when the first and second language are Chinese, English, Japanese or common "
        "Western European languages, and Windows OCR for others (Korean, Russian, ...). The OCR language only "
        "applies to Windows OCR and lists the languages whose recognizer is installed.",
    "自动（推荐）": "Automatic (recommended)",
    "RapidOCR（离线，中文更准）": "RapidOCR (offline, better for Chinese)",
    "Windows 系统 OCR": "Windows OCR",
    " 条": " entries",
    "历史记录上限": "History size",
    "留空使用系统代理，例如 http://127.0.0.1:7890": "Empty = system proxy; e.g. http://127.0.0.1:7890",
    "网络代理": "Proxy",
    " 秒": " s",
    "超时时间": "Timeout",
    "全局快捷键需至少包含 Ctrl / Alt / Shift / Win 之一（F1–F24 除外）。\n划词翻译通过模拟 Ctrl+C 获取选中文本。":
        "Global hotkeys need at least one of Ctrl / Alt / Shift / Win (except F1–F24).\n"
        "Translate selection reads the selected text by simulating Ctrl+C.",
    "勾选启用，拖动排序": "Check to enable, drag to reorder",
    "添加自定义服务": "Add custom service",
    "删除选中的自定义服务（内置服务不能删除，取消勾选即可停用）":
        "Delete the selected custom service (built-in services cannot be deleted; uncheck them instead)",
    "该服务无需配置。": "This service needs no configuration.",
    "鼠标划词后显示查询图标": "Show the query icon after selecting text with the mouse",
    "鼠标悬停在图标上即查询（否则需点击）": "Query on hovering over the icon (otherwise on click)",
    "仅在文本光标（I 形）下划选时显示图标（避免拖动文件等误触发）":
        "Only when selecting with the text cursor (I-beam)",
    "划词 / 截图翻译时窗口显示在鼠标附近": "Show the window near the mouse (selection / screenshot)",
    "窗口高度随查询结果自动调整（最高不超过手动拖拽的高度）":
        "Fit the window height to the results",
    "窗口失去焦点时自动隐藏（固定时除外）": "Hide the window when it loses focus (unless pinned)",
    "输入翻译时清空上次的输入": "Clear the previous input for input translate",
    "折叠的服务不自动查询，展开时再查（节省付费 AI 服务的费用）":
        "Query collapsed services only when expanded (saves AI costs)",
    "截图识别后自动翻译": "Translate automatically after screenshot recognition",
    "截图翻译时自动复制识别出的文字": "Copy the recognized text for screenshot translation",
    "文字识别时把自动换行的文字合并成段落": "Merge wrapped lines into paragraphs when recognizing text",
    "自动复制第一个翻译结果": "Copy the first result automatically",
    "查询单词时自动播放发音": "Play the pronunciation automatically for single words",
    "划词取词后恢复剪贴板原有内容": "Restore the clipboard after reading the selection",
    "记录查询历史（只保存在本机，可在“查询历史”窗口中搜索、收藏和清空）":
        "Record the query history (kept on this computer only)",
    "启动时显示窗口": "Show the window at startup",
    "开机自动启动": "Start with Windows",
    "清除": "Clear",
    "版本 {version}": "Version {version}",
    "（成功，但结果为空）": "(succeeded, but the result is empty)",
    "跟随系统": "Follow the system",
    "浅色": "Light",
    "深色": "Dark",
    "有道在线发音（英文）+ 系统语音": "Youdao online voice (English) + system voice",
    "仅系统语音": "System voice only",
    "<b>窗口内快捷键</b>（查询窗口激活时可用，不可修改）":
        "<b>Shortcuts in the query window</b> (while it is active; not configurable)",
    "查询 / 换行": "Query / new line",
    "简洁优雅的查词翻译工具：输入翻译、划词翻译、截图 OCR 翻译，多服务同时查询。":
        "A concise, elegant dictionary and translator: input, selection and screenshot OCR translation, "
        "querying many services at once.",
    "{current}（未安装）": "{current} (not installed)",
    "RapidOCR（未安装）": "RapidOCR (not installed)",
    "空白（手动填写）": "Blank (fill in manually)",
    "✘ 代理设置无效：{e}": "✘ Invalid proxy setting: {e}",
    "Windows 版源码：{link}": "Source code of the Windows version: {link}",
    "灵感与设计来自 macOS 版 {link}（GPL-3.0）。": "Inspired by and designed after the macOS app {link} (GPL-3.0).",
    "配置文件位置：{path}": "Configuration file: {path}",
    "{seq} 同时用于“{first}”和“{second}”": "{seq} is used for both “{first}” and “{second}”",
    "{label}：{seq} 无效（{e}）": "{label}: {seq} is invalid ({e})",
    "快捷键不能为空": "empty hotkey",
    "包含多个主键：{text}": "more than one key in {text}",
    "未知按键：{key}": "unknown key {key}",
    "缺少主键：{text}": "no key in {text}",
    "全局快捷键需要至少一个修饰键（或使用 F1–F24）": "a global hotkey needs at least one modifier (or an F-key)",
}
