# 自媒体内容生产小工具 · content_kit

> 一个文件、一条命令：把 Markdown 排成可粘贴进公众号编辑器的内联样式 HTML，顺手生成三张封面，再在发布前查一遍标题、外链和禁用词。**纯本地、离线、零上传。**

下面三张图不是设计稿，而是仓库自带的 `demo` 命令在本机实时生成的（`midnight` 配色，示例文案见 [examples/posts/sample.md](examples/posts/sample.md)）：

| 公众号横版 2.35:1 · 900×383 | 方图 1:1 · 900×900 | 小红书竖版 3:4 · 1080×1440 |
| --- | --- | --- |
| ![公众号封面](examples/covers/wechat-cover.png) | ![方图封面](examples/covers/square-cover.png) | ![小红书封面](examples/covers/xhs-cover.png) |

排版后的成品 HTML 在 [examples/sample_article.html](examples/sample_article.html)（单文件、图片已内嵌，可直接用浏览器打开预览）。

## 这是什么

- **format**：Markdown / 纯文本 → 每个标签都写满内联样式的 HTML，复制粘贴后不依赖外部 CSS。
- **cover**：一套文案同时出公众号头图、1:1 方图、小红书 3:4 竖版；深色渐变、栏目标签胶囊、大标题自动换行与缩放。
- **check**：标题字数、外链、其他平台名称、HTML 标签闭合；只提示风险，不改文案、不阻断生成。
- **demo / batch**：一条命令生成全部示例；或把一个目录里的多篇稿子批量出图出 HTML。

## 适合谁

独立开发者、副业内容创作者、一人公司：没有设计资源，也不想把稿件和账号交给来路不明的在线排版网站；希望排版、配图、自查都在自己电脑上完成。

## 3 分钟上手

需要 Python 3.8+ 和 Pillow（唯一第三方依赖）。在仓库根目录打开终端：

```bash
pip install -r requirements.txt        # 只安装 Pillow
python content_kit.py demo             # 重新生成 examples/ 下的全部示例产物
```

然后按自己的文章来：

```bash
python content_kit.py format 我的文章.md --embed-images   # -> output/article.html
python content_kit.py cover --title "标题不超过二十字" --subtitle "一句副标题" --tag "独立开发手记" --theme ember
python content_kit.py check 我的文章.md                    # 只打印报告，永远不拦你发布
```

打开 `output/article.html` → 浏览器里 `Ctrl+A` 全选、`Ctrl+C` 复制 → 粘贴进公众号编辑器即可（也可以在编辑器里「导入」）。示例稿里的占位外链 `https://example.org/notes` 会被 `check` 点名一次，这是故意留给风险提示的演示，不影响生成。

## 功能表

| 命令 | 做什么 | 产物 / 关键参数 |
| --- | --- | --- |
| `format <文件>` | Markdown / 纯文本 → 公众号可粘贴 HTML | `output/article.html`；`--embed-images` 把本地图片转 base64；`-o` 改输出路径 |
| `cover` | 生成横版 / 方图 / 竖版封面 | `output/covers/*.png`；`--title --subtitle --tag --theme --kind --input --font` |
| `check` | 标题字数、外链、禁用词、标签闭合 | 终端报告；`--title --text --html --limit --words --extra-words` |
| `demo` | 重跑全部示例 | 刷新 `examples/` 下示例文章、HTML 与三张封面 |
| `batch <目录>` | 批量处理多篇稿子 | `output/batch/<文件名>/article.html` 与 `covers/`；`--no-covers --theme --embed-images` |

## format：排版

- **支持的写法**：一级到六级标题、段落、引用（可多段）、有序 / 无序 / 简单嵌套列表、分隔线、围栏代码块（```` ``` ```` 或 `~~~`）、`**加粗**`、`*斜体*`、`~~删除线~~`、`` `行内代码` ``、`[文字](网址)`、`![说明](本地图片)`。
- **列表防乱**：有序 / 无序列表都输出成带纯文本序号（`1.`、`•`）的 `<p>`，不生成 `<ul>/<ol>/<li>`，粘贴后编号与缩进保持稳定。
- **链接降级为文字**：站外链接在公众号正文里本来就点不动，所以输出 `文字（网址）`，不生成可能被吞掉的 `<a>`。
- **安全转义**：正文里的 `<script>`、`<b>` 等原始 HTML 一律转义成文字显示；不执行、不透传。
- **输入方式**：文件路径，或写 `-` 从标准输入读取（按字节识别 UTF-8 与 GB18030，兼容 GBK 管道）；输出默认 `output/article.html`，可用 `-o` 改名。
- **可选 frontmatter**：文首用 `---` 包住 `title / subtitle / tag / theme`；`format` 会据此自动生成文首标题区（若正文第一个非空行已经是一级标题，则不重复生成标题区）。例如：

```markdown
---
title: 一个人做内容：先把重复劳动交给脚本
subtitle: 独立开发者的轻量自动化工作流
tag: 独立开发手记
theme: midnight
---

## 正文从这里开始
```

- **图片**：不加 `--embed-images` 时保留原相对路径（相对于输出 HTML 所在目录能访问即可）；加上后只读取本地文件转成 `data:` 内嵌。**远程图片与 `javascript:` 等协议一律不加载**，直接显示文字占位，生成的 HTML 不会自动联网；请先下载到本地再内嵌。找不到的本地图片同样用文字占位，不把本机路径写进 HTML。查找顺序：原样路径 → Markdown 所在目录 → 输出文件所在目录。
- **边界**：不渲染表格、脚注、数学公式、任务列表勾选框；中文段落内单个换行会变成 `<br>`，空行才分段。超长文建议先拆小节。

## cover：封面

| `--kind` | 尺寸 | 说明 |
| --- | --- | --- |
| `wechat` | 900×383 | 公众号横版 2.35:1，标题 52→36px 自动缩放 |
| `square` | 900×900 | 方图 1:1，标题 70→44px 自动缩放 |
| `xhs`（默认 `all` 全出） | 1080×1440 | 竖版 3:4，标题 116→60px；底部固定预留 240px 安全留白 |

- **三套配色**：`midnight`（午夜蓝紫，默认）、`ember`（余烬暖橙）、`forest`（森野墨绿）。`--theme` 在命令行指定，或在 Markdown 的 frontmatter 里写 `theme`。
- **文案来源**：`--title / --subtitle / --tag` 直接给；或用 `--input 文章.md` 从 frontmatter 读取默认值（命令行参数优先）。`--tag` 不填时默认「内容手记」，传 `--tag ""` 可隐藏；`--title` 里可以手动加换行符指定断行。
- **不截断**：标题按像素宽度自动换行（中文按字、英文按词，避开段末孤字），字号放不下会自动缩小；最小字号仍放不下时**明确报错**并提示精简文案，不会输出被裁掉或溢出画布的图。
- **字体**：按 `msyhbd.ttc / msyh.ttc / simhei.ttf / Dengb.ttf / simsun.ttc`（Windows）及 Noto CJK、文泉驿、苹方等（Linux / macOS）的顺序查找系统中文字体。全都找不到时回退到 DejaVu 或 Pillow 默认字体，并在终端提示「中文可能显示为方块」；可用 `--font 字体文件路径` 或环境变量 `CONTENT_KIT_FONT` 指定自己的中文字体。
- **纯本地素材**：背景渐变、柔光、圆环均由 Pillow 现画，成图不含二维码、水印或任何平台 Logo；图片以 RGB PNG 保存。

## check：发布前自查

```bash
python content_kit.py check 我的文章.md
python content_kit.py check --title "一个不算短的标题示例文字超过二十个字了" --text "正文提到小红书和 https://example.org/x"
python content_kit.py check --title "短标题" --words "招稿,加我" --extra-words "引流"
```

- **标题字数**：默认公众号、小红书都是 **≤20 字**；标点与表情计入，首尾空白不计（表情按 Unicode 码点计数，组合表情可能与平台计数略有出入）。`--platform wechat|xhs|all` 选择按哪个平台输出，`--limit N` 覆盖上限；超限只显示 `[超限]`。
- **外链**：扫描标题和正文里的 `http(s)://` 与 `www.`；`https://example.org/a?x=1，` 这类后接中文标点的写法会自动去掉结尾标点再显示。
- **禁用词**：内置 17 个常见其他平台名称（B站、bilibili、哔哩哔哩、小红书、抖音、快手、淘宝、天猫、京东、拼多多、微信、公众号、视频号、微博、知乎、今日头条、西瓜视频），ASCII 部分不区分大小写。`--words "词A,词B"` **覆盖**词表（`--words ""` 可清空），`--extra-words` 在现有词表上**追加**。
- **HTML 闭合**：`--html 文件` 或直接把 `.html` 作为输入，检查未闭合 / 多余 / 错配的标签（`img、br、hr、meta` 等空元素不误报）。
- **只提示不阻断**：所有风险都是提示；命令退出码为 0（只有用法 / 读写错误才非 0），报告是启发式的，无法替代平台官方规则与人工复核。

## batch 与测试

```bash
python content_kit.py batch examples/posts --outdir output/batch --theme midnight
python -m unittest discover -s tests -v
```

`batch` 读取目录下的 `.md / .markdown / .txt`，每篇按 frontmatter 或文件名生成 `<outdir>/<文件名>/article.html` 与 `covers/`；单篇失败会提示并跳过，继续处理其余稿件（有跳过时退出码为 1）。仓库附 26 个 `unittest` 用例，覆盖转义与列表、标题字数、外链与禁用词、HTML 闭合、图片内嵌与协议拦截、封面尺寸与超长标题、字体回退以及 CLI 端到端流程。

## 示例产物

- [examples/posts/sample.md](examples/posts/sample.md)：原创通用示例稿（标题 17 字），也是 `demo` 的输入。
- [examples/sample_raw.md](examples/sample_raw.md)：`demo` 留存的原始 Markdown 副本。
- [examples/sample_article.html](examples/sample_article.html)：排版成品，单张方图以 base64 内嵌。
- [examples/covers/](examples/covers/)：`wechat-cover.png`（900×383）、`square-cover.png`（900×900）、`xhs-cover.png`（1080×1440）。

## 安全说明

- 本仓库**不含任何账号、AppID、AppSecret、Cookie、Token、公司信息、手机号、邮箱或本机绝对路径**；示例中的 `https://example.org/notes` 是保留域名占位符。
- 代码只依赖 Python 标准库与 Pillow，**不含任何联网请求逻辑**：不发请求、不上传稿件或图片、不写遥测、不接入微信 / B站 / 小红书等任何平台的 API。
- 想真正自动发布，需要你自行接入平台官方 API，并把凭据放在环境变量或密钥管理工具里；不要把密钥写进文章、前端或本仓库。
- 生成的 HTML 只含内联样式、文字与内嵌图片，不引用远程图片、字体或 CSS，不含脚本；`check` 的词表与规则是经验规则，请结合平台最新规范人工确认。

## License

[MIT License](LICENSE) © 2026 bianshenwei。可自由使用、修改、再发布，请保留版权与许可声明。
