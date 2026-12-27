# -*- coding: utf-8 -*-
"""content_kit.py 的基础回归测试。

运行：python -m unittest discover -s tests -v
（只用标准库 unittest 与项目自带的 Pillow 依赖，不会联网。）
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import content_kit as ck  # noqa: E402

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None


class FrontmatterTests(unittest.TestCase):
    def test_parse_optional_frontmatter(self):
        meta, body, found = ck.split_frontmatter("---\ntitle: \"带引号的标题\"\nTag: 手记\n# 注释行\ntheme: ember\n---\n\n正文\n")
        self.assertTrue(found)
        self.assertEqual(meta["title"], "带引号的标题")
        self.assertEqual(meta["tag"], "手记")
        self.assertEqual(meta["theme"], "ember")
        self.assertNotIn("title", body)
        self.assertEqual(body.strip(), "正文")

    def test_no_frontmatter_or_unclosed(self):
        meta, body, found = ck.split_frontmatter("# 标题\n\n正文")
        self.assertFalse(found)
        self.assertEqual(meta, {})
        self.assertIn("正文", body)
        # 没有闭合的 --- 不当作 frontmatter
        meta, body, found = ck.split_frontmatter("---\n普通分隔线\n正文")
        self.assertFalse(found)


class FormatTests(unittest.TestCase):
    def test_blocks_inline_styles_escaping_and_plain_text_lists(self):
        source = (
            "---\n"
            "title: 标题 <演示> & 测试\n"
            "subtitle: 副标题\n"
            "tag: #手记\n"
            "theme: ember\n"
            "---\n\n"
            "## 二级标题\n\n"
            "第一段 **加粗** 与 *斜体* 还有 ~~删除~~ 和 `a<b>`，以及 <script>alert('x')</script>。\n\n"
            "> 引用一行\n\n"
            "- 无序甲\n"
            "- 无序乙 **重点**\n\n"
            "1. 有序一\n"
            "2. 有序二\n\n"
            "```python\nprint('<hi>')\n```\n"
        )
        ctx = ck.RenderContext()
        doc, info = ck.convert_markdown(source, ctx, fallback_title="fallback")

        # frontmatter -> 文档标题区
        self.assertEqual(info["title"], "标题 <演示> & 测试")
        self.assertTrue(info["has_header"])
        self.assertEqual(info["meta"]["theme"], "ember")
        self.assertIn("<title>标题 &lt;演示&gt; &amp; 测试</title>", doc)
        self.assertIn(">手记</p>", doc)
        self.assertIn(">副标题</p>", doc)
        self.assertIn('<h1 style="margin: 0 0 10px;', doc)

        # 行内样式与转义
        self.assertIn("<strong", doc)
        self.assertIn(">加粗</strong>", doc)
        self.assertIn(">斜体</em>", doc)
        self.assertIn(">删除</del>", doc)
        self.assertIn(">a&lt;b&gt;</code>", doc)
        self.assertNotIn("<script>", doc)
        self.assertIn("&lt;script&gt;alert(&#39;x&#39;)&lt;/script&gt;", doc)
        self.assertIn("&lt;hi&gt;", doc)

        # 块级元素
        self.assertIn('<h2 style="', doc)
        self.assertIn(">二级标题</h2>", doc)
        self.assertIn("<blockquote style=", doc)
        self.assertIn("引用一行", doc)
        self.assertIn("<pre style=", doc)

        # 列表必须是纯文本序号段落，不能出现 ul/ol/li
        for forbidden_tag in ("<ul", "<ol", "<li"):
            self.assertNotIn(forbidden_tag, doc)
        self.assertIn(">•</span>&nbsp;", doc)
        self.assertEqual(doc.count(">•</span>"), 2)
        self.assertIn(">1.</span>&nbsp;", doc)
        self.assertIn(">2.</span>&nbsp;", doc)
        self.assertIn(">重点</strong>", doc)

        # 生成的 HTML 标签必须全部闭合
        self.assertEqual(ck.check_html_text(doc), [])

    def test_h1_fallback_and_no_duplicate_header(self):
        ctx = ck.RenderContext()
        doc, info = ck.convert_markdown("# 自带标题\n\n正文", ctx, fallback_title="fallback")
        self.assertEqual(info["title"], "自带标题")
        self.assertFalse(info["has_header"])
        self.assertEqual(doc.count("<h1"), 1)
        self.assertIn("<title>自带标题</title>", doc)

        # frontmatter title 已存在、正文也已有一级标题时不再重复生成标题区
        doc, info = ck.convert_markdown("---\ntitle: 元数据标题\ntag: 栏目\n---\n# 正文大标题\n\n正文", ctx)
        self.assertEqual(info["title"], "元数据标题")
        self.assertFalse(info["has_header"])
        self.assertNotIn("栏目</p>", doc)
        self.assertEqual(doc.count("<h1"), 1)

    def test_plain_text_linebreaks_nesting_and_dash_hr(self):
        ctx = ck.RenderContext()
        doc, _ = ck.convert_markdown("第一行\n第二行\n\n---\n\n- 一级\n  - 二级\n    - 三级\n\n3. 从三开始\n4. 接着四\n", ctx)
        self.assertIn("第一行<br>第二行", doc)
        self.assertIn("<hr style=", doc)
        self.assertEqual(doc.count(">•</span>"), 3)
        # 无序列表缩进 22px / 级；有序列表缩进 28px / 级
        self.assertIn("padding-left: 22px; text-indent: -22px;", doc)
        self.assertIn("padding-left: 44px; text-indent: -22px;", doc)
        self.assertIn("padding-left: 66px; text-indent: -22px;", doc)
        self.assertIn(">3.</span>", doc)
        self.assertIn(">4.</span>", doc)
        self.assertEqual(ck.check_html_text(doc), [])

    def test_code_and_html_injection_are_inert(self):
        ctx = ck.RenderContext()
        doc, _ = ck.convert_markdown("`<img src=x onerror=alert(1)>` 和 <b>粗体</b> 以及 [链接](https://example.org/a)", ctx)
        self.assertNotIn("<img", doc)
        self.assertNotIn("<b>", doc)
        self.assertIn("&lt;b&gt;粗体&lt;/b&gt;", doc)
        # 链接转成「文字（网址）」纯样式，不生成可点击的 a 标签
        self.assertNotIn("<a ", doc)
        self.assertIn(">链接</span>", doc)
        self.assertIn("https://example.org/a", doc)
        self.assertEqual(ck.check_html_text(doc), [])

    @unittest.skipIf(Image is None, "Pillow 未安装")
    def test_embed_local_image_and_missing_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            source_dir = tmp_path / "posts"
            output_dir = tmp_path / "out"
            source_dir.mkdir()
            output_dir.mkdir()
            Image.new("RGB", (4, 4), (200, 30, 30)).save(output_dir / "figure.png")

            ctx = ck.RenderContext(embed_images=True, source_dir=source_dir, output_dir=output_dir)
            doc, _ = ck.convert_markdown("![示例图](figure.png)\n\n![丢失图](missing.png)", ctx)
            self.assertEqual(ctx.embedded_images, 1)
            self.assertIn('src="data:image/png;base64,', doc)
            self.assertIn('alt="示例图"', doc)
            self.assertIn("[图片缺失：丢失图", doc)
            # 不把本机绝对路径写进 HTML
            self.assertNotIn(str(tmp_path), doc)
            self.assertNotIn("missing.png", doc)
            self.assertTrue(any("找不到本地图片" in w for w in ctx.warnings))

            # 未启用内嵌：保留相对路径
            ctx2 = ck.RenderContext(embed_images=False, source_dir=source_dir, output_dir=output_dir)
            doc2, _ = ck.convert_markdown("![示例图](figure.png)", ctx2)
            self.assertIn('src="figure.png"', doc2)
            self.assertNotIn("data:image", doc2)

    def test_remote_image_never_fetched(self):
        ctx = ck.RenderContext(embed_images=True)
        doc, _ = ck.convert_markdown("![远程](https://example.invalid/a.png)", ctx)
        # 离线工具不加载远程图片：连 <img src> 都不生成，避免浏览器预览时偷偷联网
        self.assertNotIn("<img", doc)
        self.assertNotIn("example.invalid", doc)
        self.assertIn("[远程图片未加载：远程，请下载到本地后内嵌]", doc)
        self.assertEqual(ctx.embedded_images, 0)
        self.assertTrue(any("不加载远程图片" in w for w in ctx.warnings))

    def test_unsafe_image_schemes_are_blocked(self):
        ctx = ck.RenderContext(embed_images=False)
        doc, _ = ck.convert_markdown("![危险](javascript:void(0)) 和 ![数据](data:image/svg+xml;base64,PHN2Zz4=)", ctx)
        self.assertNotIn("javascript:", doc)
        self.assertNotIn("<img", doc)
        self.assertIn("[图片地址不受支持：危险]", doc)
        self.assertTrue(any("不支持的图片地址协议" in w for w in ctx.warnings))
        self.assertTrue(any("仅支持内嵌的 png/jpg/gif/webp/bmp" in w for w in ctx.warnings))


class CheckTests(unittest.TestCase):
    def test_title_length_counts_punctuation_and_limits(self):
        twenty = "标" * 20
        r = ck.check_copy(twenty, "")
        self.assertEqual(r.title_len, 20)
        self.assertFalse(r.over_limit)
        self.assertTrue(r.ok)
        self.assertEqual(r.limits, {"wechat": 20, "xhs": 20})

        r = ck.check_copy("标" * 21, "")
        self.assertEqual(r.title_len, 21)
        self.assertTrue(r.over_limit)
        self.assertFalse(r.ok)

        # 标点计入字数：18 字 + 2 个标点 = 20，不超限；再多一个标点就超
        self.assertFalse(ck.check_copy("标" * 18 + "！？", "").over_limit)
        self.assertTrue(ck.check_copy("标" * 19 + "！？", "").over_limit)
        # 首尾空白不计入
        self.assertEqual(ck.check_copy("  短标题  ", "").title_len, 3)

    def test_platform_selection_and_custom_limit(self):
        self.assertEqual(ck.check_copy("标" * 8, "", platform="wechat").limits, {"wechat": 20})
        self.assertEqual(ck.check_copy("标" * 8, "", platform="xhs").limits, {"xhs": 20})
        r = ck.check_copy("标" * 8, "", platform="xhs", limit=7)
        self.assertTrue(r.over_limit)
        self.assertEqual(r.limits, {"xhs": 7})
        self.assertFalse(ck.check_copy("标" * 8, "", limit=8).over_limit)
        with self.assertRaises(ck.KitError):
            ck.check_copy("标题", "", limit=-1)

    def test_scan_external_links_and_words_without_blocking(self):
        body = (
            "第一行没问题\n"
            "欢迎关注小红书和 Bilibili，再到抖音看看。\n"
            "链接：https://example.org/a?x=1，官网 www.example.com/path。\n"
            "重复 小红书 小红书"
        )
        r = ck.check_copy("正常标题", body)
        self.assertFalse(r.over_limit)
        self.assertEqual([f.term for f in r.external_links], ["https://example.org/a?x=1", "www.example.com/path"])
        words = [f.term for f in r.forbidden]
        self.assertEqual(words.count("小红书"), 3)
        self.assertEqual(words.count("bilibili"), 1)  # 大小写不敏感，记录词表中的写法
        self.assertEqual(words.count("抖音"), 1)
        self.assertIn("正文第 2 行", [f.location for f in r.forbidden])
        self.assertFalse(r.ok)
        report_text = ck.format_check_report(r)
        self.assertIn("仅提示，不阻断", report_text)
        self.assertIn("2 处", report_text)

    def test_markdown_link_trailing_punctuation_trimmed(self):
        r = ck.check_copy("标题", "可以从这篇笔记开始：[把重复的事写成脚本](https://example.org/notes)。")
        self.assertEqual([f.term for f in r.external_links], ["https://example.org/notes"])

    def test_custom_and_extra_words_and_title_scan(self):
        r = ck.check_copy("标题", "这里有招聘信息和小红书")
        self.assertEqual([f.term for f in r.forbidden], ["小红书"])
        r = ck.check_copy("标题", "这里有招聘信息和小红书", words=["招聘"])
        self.assertEqual([f.term for f in r.forbidden], ["招聘"])
        self.assertEqual(r.words_scanned, 1)
        r = ck.check_copy("标题", "这里有招聘信息和小红书", extra_words=["招聘", "信息"])
        terms = [f.term for f in r.forbidden]
        self.assertIn("招聘", terms)
        self.assertIn("信息", terms)
        self.assertIn("小红书", terms)
        r = ck.check_copy("欢迎关注小红书", "")
        self.assertEqual([(f.location, f.term) for f in r.forbidden], [("标题", "小红书")])

    def test_html_only_report_and_tag_balance(self):
        good = '<section><p>ok</p><img src="x"><br><hr><!-- 注释 <div> --></section>'
        self.assertEqual(ck.check_html_text(good), [])
        bad = ck.check_html_text("<section><p>text</section>")
        self.assertTrue(bad)
        self.assertTrue(any("未闭合" in issue for issue in bad))
        extra = ck.check_html_text("<div></span></div>")
        self.assertTrue(any("</span>" in issue for issue in extra))
        report = ck.check_copy(None, "", html_issues=ck.check_html_text(good), html_checked=True)
        self.assertTrue(report.ok)
        self.assertIn("HTML 标签闭合：[OK]", ck.format_check_report(report))


class CoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if Image is None:
            raise unittest.SkipTest("Pillow 未安装，跳过封面测试")
        cls.fonts = ck.FontBook(on_warn=lambda _message: None)

    def test_cover_sizes_and_themes(self):
        expected = {"wechat": (900, 383), "square": (900, 900), "xhs": (1080, 1440)}
        for kind, size in expected.items():
            image = ck.render_cover(kind, "标题自动换行测试", "副标题", "标签", "midnight", self.fonts)
            self.assertEqual(image.size, size)
            self.assertEqual(image.mode, "RGB")
        for theme in ("ember", "forest"):
            image = ck.render_cover("wechat", "配色主题测试", "副标题", "标签", theme, self.fonts)
            self.assertEqual(image.size, (900, 383))
        self.assertEqual(set(ck.THEMES), {"midnight", "ember", "forest"})

    def test_blank_title_and_overlong_title_raise(self):
        with self.assertRaises(ck.CoverError):
            ck.render_cover("wechat", "   ", "副标题", "", "midnight", self.fonts)
        # 超长标题必须明确报错，而不是悄悄截断或画出画布
        with self.assertRaises(ck.CoverError):
            ck.render_cover("wechat", "这是一个特别特别长的标题" * 6, "", "标签", "midnight", self.fonts)

    def test_long_title_shrinks_within_limits(self):
        title = "这是一个稍微长一点的标题用来验证自动换行和字号缩小是否正常"
        spec = ck.COVER_SPECS["wechat"]
        layout = ck._fit_layout(title, "副标题也稍微长一点点看看效果如何", spec, self.fonts)
        self.assertLessEqual(layout["title_size"], 52)
        self.assertGreaterEqual(layout["title_size"], 36)
        self.assertLessEqual(len(layout["title_lines"]), 3)
        block_h = layout["title_h"] + layout["sub_gap"] + layout["subtitle_h"]
        self.assertLessEqual(layout["zone_top"] + block_h, layout["zone_bottom"])
        # 所有标题行都不超过可用宽度（允许半个字宽的标点悬挂）
        for line in layout["title_lines"]:
            self.assertLessEqual(
                layout["title_font"].getlength(line), layout["max_w"] + 0.5 * layout["title_size"]
            )
        image = ck.render_cover("wechat", title, "副标题也稍微长一点点看看效果如何", "标签", "ember", self.fonts)
        self.assertEqual(image.size, (900, 383))

    def test_wrap_avoids_single_character_widow(self):
        font = self.fonts.get("bold", 78)
        lines = ck.wrap_text("一个人做内容：先把重复劳动交给脚本", font, 635.0)
        self.assertGreaterEqual(len(lines), 2)
        self.assertGreater(len(lines[-1]), 1)
        self.assertEqual("".join(lines), "一个人做内容：先把重复劳动交给脚本")
        # 英文按词换行，不从单词中间断开
        font52 = self.fonts.get("bold", 52)
        lines = ck.wrap_text("Python 3.11 + Pillow 本地封面生成实战", font52, 300.0)
        for line in lines:
            for word in ("Python", "Pillow"):
                self.assertFalse(word.startswith(line.strip()) and len(line.strip()) < len(word), line)
        self.assertIn("Python", " ".join(lines))

    def test_xhs_keeps_bottom_safe_area_blank(self):
        title = "一个人做内容：先把重复劳动交给脚本"
        spec = ck.COVER_SPECS["xhs"]
        layout = ck._fit_layout(title, "独立开发者的轻量自动化工作流", spec, self.fonts)
        self.assertEqual(spec["safe_bottom"], 240)
        block_h = layout["title_h"] + layout["sub_gap"] + layout["subtitle_h"]
        y_title = layout["zone_top"] + round((layout["zone_h"] - block_h) * spec["anchor"])
        self.assertLessEqual(y_title + block_h, 1440 - 240)

    def test_generate_covers_writes_png_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = ck.generate_covers("测试标题", "副标题", "标签", "midnight", outdir=tmp, fonts=self.fonts)
            self.assertEqual([p.name for p, _ in results], ["wechat-cover.png", "square-cover.png", "xhs-cover.png"])
            for path, size in results:
                self.assertTrue(path.is_file())
                with Image.open(path) as img:
                    self.assertEqual(img.size, size)
                    self.assertEqual(img.format, "PNG")
            only = ck.generate_covers("测试标题", "", "", "forest", outdir=tmp, kinds=["wechat"], fonts=self.fonts)
            self.assertEqual(len(only), 1)
            self.assertEqual(only[0][1], (900, 383))

    def test_missing_font_fallback_warns(self):
        original = ck._font_candidates
        ck._font_candidates = lambda style: ([Path("Z:/no-such-cjk-font.ttc")], [Path("Z:/no-such-dejavu.ttf")])
        try:
            warnings = []
            fonts = ck.FontBook(on_warn=warnings.append)
            image = ck.render_cover("wechat", "Fallback 123", "no cjk font", "TAG", "forest", fonts)
            self.assertEqual(image.size, (900, 383))
            self.assertTrue(warnings)
            self.assertIn("回退", warnings[0])
        finally:
            ck._font_candidates = original


class CliTests(unittest.TestCase):
    def _run(self, *args, cwd=None):
        return subprocess.run(
            [sys.executable, "-B", str(ROOT / "content_kit.py"), *args],
            cwd=str(cwd or ROOT),
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    def test_cli_format_then_html_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            post = tmp_path / "post.md"
            post.write_text("---\ntitle: 测试文章\n---\n\n## 小节\n\n正文 **重点** 和 `code`。\n", encoding="utf-8")
            out = tmp_path / "out" / "article.html"
            result = self._run("format", str(post), "-o", str(out), cwd=tmp_path)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(out.is_file())
            html_text = out.read_text(encoding="utf-8")
            self.assertIn("测试文章", html_text)
            self.assertIn("font-weight: bold", html_text)
            checked = self._run("check", str(out), "--title", "测试文章", cwd=tmp_path)
            self.assertEqual(checked.returncode, 0, checked.stderr)
            self.assertIn("HTML 标签闭合：[OK]", checked.stdout)

            # 风险只提示，不阻断：退出码仍为 0
            risky = self._run(
                "check",
                "--title",
                "标" * 21,
                "--text",
                "看 https://example.com/x 和 www.example.org 以及 小红书 抖音",
                cwd=tmp_path,
            )
            self.assertEqual(risky.returncode, 0, risky.stderr)
            self.assertIn("[超限]", risky.stdout)
            self.assertIn("https://example.com/x", risky.stdout)
            self.assertIn("www.example.org", risky.stdout)
            self.assertIn("外链（http/https/www）：2 处", risky.stdout)
            self.assertIn("禁用词：2 处", risky.stdout)
            self.assertNotIn("example.com/x和", risky.stdout)

    def test_cli_cover_from_frontmatter_and_custom_words(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            post = tmp_path / "cover.md"
            post.write_text("---\ntitle: 命令行封面\nsubtitle: 从 frontmatter 读取\ntag: 测试\ntheme: ember\n---\n\n正文\n", encoding="utf-8")
            outdir = tmp_path / "covers"
            result = self._run("cover", "--input", str(post), "--kind", "square", "--outdir", str(outdir), cwd=tmp_path)
            self.assertEqual(result.returncode, 0, result.stderr)
            cover = outdir / "square-cover.png"
            self.assertTrue(cover.is_file())
            with Image.open(cover) as img:
                self.assertEqual(img.size, (900, 900))
            self.assertIn("900x900", result.stdout)

            # 自定义禁用词覆盖默认词表：小红书不再被默认拦截，只命中自定义词
            checked = self._run("check", "--title", "标题", "--text", "小红书里提到副业", "--words", "副业", cwd=tmp_path)
            self.assertEqual(checked.returncode, 0, checked.stderr)
            self.assertIn("禁用词：1 处（当前词表 1 个）", checked.stdout)
            self.assertIn("副业", checked.stdout)
            self.assertNotIn("小红书\n", checked.stdout)

    def test_cli_stdin_uses_utf8_pipe(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            out = tmp_path / "from-stdin.html"
            source = "# 来自标准输入的标题\n\n正文 **加粗** 与 <script>x</script>\n\n- 甲\n- 乙\n"
            result = subprocess.run(
                [sys.executable, "-B", str(ROOT / "content_kit.py"), "format", "-", "-o", str(out)],
                input=source.encode("utf-8"),
                capture_output=True,
                timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
            html_text = out.read_text(encoding="utf-8")
            self.assertIn("<title>来自标准输入的标题</title>", html_text)
            self.assertIn("&lt;script&gt;x&lt;/script&gt;", html_text)
            self.assertNotIn("<ul", html_text)

            checked = subprocess.run(
                [sys.executable, "-B", str(ROOT / "content_kit.py"), "check", "-"],
                input="---\ntitle: 标准输入标题\n---\n\n正文提到小红书\n".encode("utf-8"),
                capture_output=True,
                timeout=120,
            )
            self.assertEqual(checked.returncode, 0, checked.stderr.decode("utf-8", errors="replace"))
            stdout = checked.stdout.decode("utf-8", errors="replace")
            self.assertIn("标准输入标题", stdout)
            self.assertIn("小红书", stdout)

    def test_cli_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            posts = tmp_path / "posts"
            posts.mkdir()
            (posts / "a.md").write_text("---\ntitle: 第一篇\ntag: 手记\n---\n\n正文一\n", encoding="utf-8")
            (posts / "b.md").write_text("---\ntitle: 第二篇\ntheme: ember\n---\n\n正文二\n", encoding="utf-8")
            (posts / "notes.txt").write_text("没有标题的纯文本\n", encoding="utf-8")
            outdir = tmp_path / "batch"
            result = self._run("batch", str(posts), "--outdir", str(outdir), cwd=tmp_path)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("成功 3 篇", result.stdout)
            for stem, title in (("a", "第一篇"), ("b", "第二篇"), ("notes", "notes")):
                html = outdir / stem / "article.html"
                self.assertTrue(html.is_file(), stem)
                self.assertIn(title, html.read_text(encoding="utf-8"))
                self.assertTrue((outdir / stem / "covers" / "wechat-cover.png").is_file())
                self.assertTrue((outdir / stem / "covers" / "xhs-cover.png").is_file())
            # --no-covers --embed-images 组合同样可用
            outdir2 = tmp_path / "batch2"
            result2 = self._run("batch", str(posts), "--outdir", str(outdir2), "--no-covers", cwd=tmp_path)
            self.assertEqual(result2.returncode, 0, result2.stdout + result2.stderr)
            self.assertFalse((outdir2 / "a" / "covers").exists())
            self.assertTrue((outdir2 / "a" / "article.html").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
