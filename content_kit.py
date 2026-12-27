#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""content_kit.py - 自媒体内容生产小工具（纯本地、离线、零上传）。

子命令：
  format  Markdown / 纯文本 -> 带内联样式的 HTML（可粘贴进公众号编辑器）
  cover   生成公众号 2.35:1、1:1、小红书 3:4 三张通用封面
  check   标题字数、外链、禁用词、HTML 标签闭合检查（只提示、不阻断）
  demo    一键重新生成 examples/ 下的示例产物
  batch   批量处理一个目录里的 Markdown / 纯文本

依赖：Python 3.8+ 与 Pillow（仅封面功能需要）。不联网、不接入任何平台 API、
不读取任何账号凭据、不上传任何数据。
"""
from __future__ import annotations

import argparse
import base64
import os
import re
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

try:  # Pillow 只在生成封面时才真正用到，其余功能缺它也能跑
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    _PIL_IMPORT_ERROR: Optional[BaseException] = None
except Exception as exc:  # pragma: no cover - 环境里没装 Pillow 时给出友好提示
    Image = ImageDraw = ImageFilter = ImageFont = None  # type: ignore
    _PIL_IMPORT_ERROR = exc

__version__ = "1.0.0"
BASE_DIR = Path(__file__).resolve().parent

ACCENT = "#2f6fed"
TEXT_MAIN = "#333333"
TEXT_STRONG = "#1f2328"
TEXT_MUTED = "#7a7f87"

# ============================================================================
# 通用小工具
# ============================================================================


class KitError(Exception):
    """可预期的使用错误，CLI 捕获后只打印友好提示。"""


class CoverError(KitError):
    """封面文字无法在画布内完整排版。"""


def _read_text(path: Path) -> str:
    """读取文本：优先 UTF-8（含 BOM），失败再按 GB18030（兼容 GBK）。"""
    path = Path(path)
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise KitError(f"读取失败：{path}（{exc}）")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise KitError(f"无法识别文件编码（请另存为 UTF-8）：{path}")


def _read_stdin_text() -> str:
    """按字节读取标准输入再解码，避免 Windows 管道默认按 GBK 解码 UTF-8 文本。"""
    buffer = getattr(sys.stdin, "buffer", None)
    if buffer is None:  # 测试或嵌入选环境可能替换成纯文本流
        return sys.stdin.read()
    raw = buffer.read()
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise KitError("无法识别标准输入编码，请改用 UTF-8 编码的文本")


def _write_text(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _escape_html(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&#39;")
    )


def _display_path(path: Path, base: Optional[Path] = None) -> str:
    base = Path(base) if base is not None else Path.cwd()
    try:
        return Path(os.path.relpath(str(Path(path).resolve()), str(base.resolve()))).as_posix()
    except ValueError:  # 例如 Windows 上跨盘符
        return Path(path).as_posix()


def _ensure_utf8_stdio() -> None:
    """尽量让标准输出用 UTF-8，避免 Windows 默认 GBK 管道下中文乱码。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except (AttributeError, ValueError, OSError):
            pass


# ============================================================================
# 一、Markdown / 纯文本 -> 内联样式 HTML
# ============================================================================

FM_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.S)
H1_RE = re.compile(r"^[ \t]{0,3}#[ \t]+(.*?)[ \t]*$", re.M)
HEADING_RE = re.compile(r"^[ \t]{0,3}(#{1,6})[ \t]+(.*?)[ \t]*$")
HR_RE = re.compile(r"^[ \t]{0,3}(?:(?:\*[ \t]*){3,}|(?:-[ \t]*){3,}|(?:_[ \t]*){3,})$")
UL_RE = re.compile(r"^([ \t]*)[-*+][ \t]+(.*)$")
OL_RE = re.compile(r"^([ \t]*)(\d{1,9})[.)][ \t]+(.*)$")
QUOTE_RE = re.compile(r"^[ \t]{0,3}>[ \t]?(.*)$")
FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*([^`\s]*)[ \t]*$")
FENCE_CLOSE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})[ \t]*$")

CODE_RE = re.compile(r"(`+)(.+?)\1", re.S)
IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
LINK_RE = re.compile(r"\[([^\]]+)\]\(\s*([^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
TOKEN_RE = re.compile(r"\x00(\d+)\x00")

IMAGE_STYLE = "display: block; max-width: 100%; height: auto; margin: 0 auto; border-radius: 8px;"
CODE_STYLE = (
    "padding: 2px 5px; border-radius: 4px; background-color: #f3f4f6; color: #c7254e; "
    "font-family: Consolas, Menlo, monospace; font-size: 14px; word-break: break-all;"
)
STRONG_OPEN = '<strong style="font-weight: bold; color: #1f2328;">'
EM_OPEN = '<em style="font-style: italic;">'
DEL_OPEN = '<del style="text-decoration: line-through; opacity: 0.75;">'


@dataclass
class RenderContext:
    """一次排版转换的上下文（图片路径解析、告警收集）。"""

    embed_images: bool = False
    source_dir: Optional[Path] = None
    output_dir: Optional[Path] = None
    warnings: List[str] = field(default_factory=list)
    embedded_images: int = 0


def split_frontmatter(text: str) -> Tuple[Dict[str, str], str, bool]:
    """拆分可选的简单 frontmatter（--- 包裹的 key: value），返回 (meta, body, 是否存在)。"""
    text = _normalize_newlines(text).lstrip("\ufeff")
    match = FM_RE.match(text)
    if not match:
        return {}, text, False
    meta: Dict[str, str] = {}
    for line in match.group(1).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        key = key.strip().lower()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key:
            meta[key] = value
    return meta, text[match.end():], True


def _strip_closing_hashes(text: str) -> str:
    return re.sub(r"[ \t]+#+[ \t]*$", "", text).strip()


def first_h1(body: str) -> str:
    """取正文里第一个一级标题的纯文本，用作缺省标题。"""
    match = H1_RE.search(body or "")
    if not match:
        return ""
    return _plain_inline(_strip_closing_hashes(match.group(1))).strip()


def _plain_inline(text: str) -> str:
    """把行内 Markdown 标记去掉，只留可读文字（用于标题与 alt 处理）。"""
    s = IMAGE_RE.sub("", text)
    s = LINK_RE.sub(lambda m: m.group(1), s)
    s = CODE_RE.sub(lambda m: m.group(2), s)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"__(.+?)__", r"\1", s)
    s = re.sub(r"~~(.+?)~~", r"\1", s)
    s = re.sub(r"(?<!\*)\*(?!\s)(.+?)(?<!\s)\*(?!\*)", r"\1", s)
    s = re.sub(r"(?<![A-Za-z0-9_])_(?!\s)(.+?)(?<!\s)_(?![A-Za-z0-9_])", r"\1", s)
    return s


def _locate_local_image(src: str, ctx: RenderContext) -> Optional[Path]:
    """按「原样路径 -> Markdown 所在目录 -> 输出文件所在目录」查找本地图片。"""
    raw = Path(src).expanduser()
    if raw.is_absolute():
        return raw if raw.is_file() else None
    for base in (ctx.source_dir, ctx.output_dir):
        if base is not None:
            candidate = Path(base) / raw
            if candidate.is_file():
                return candidate
    return None


_IMAGE_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
}


def _image_tag(src: str, alt: str, ctx: RenderContext) -> str:
    """把 Markdown 图片语法转成 <img>。只允许本地文件（转 base64）或位图 data URI，
    远程图片 / 其它协议一律用文字占位，确保生成的 HTML 不会自动发起网络请求。"""
    cleaned_src = src.strip()
    alt_text = _plain_inline(alt).strip()
    alt_attr = _escape_html(alt_text)
    alt_label = alt_text or "未命名"
    lower = cleaned_src.lower()
    is_remote = lower.startswith(("http://", "https://", "//"))
    is_data = lower.startswith("data:image/")

    if is_data:
        if re.match(r"^data:image/(?:png|jpe?g|gif|webp|bmp);base64,", lower):
            return f'<img src="{_escape_html(cleaned_src)}" alt="{alt_attr}" style="{IMAGE_STYLE}">'
        ctx.warnings.append("仅支持内嵌的 png/jpg/gif/webp/bmp base64 图片，已跳过其它 data URI")
        return f'<span style="color: #c0392b; font-size: 14px;">[图片格式不受支持：{alt_label}]</span>'

    if is_remote:
        ctx.warnings.append(f"离线模式不加载远程图片：{cleaned_src[:80]}（请下载到本地再用 --embed-images 内嵌）")
        return f'<span style="color: #c0392b; font-size: 14px;">[远程图片未加载：{alt_label}，请下载到本地后内嵌]</span>'

    # 拦截 javascript: / file: / ftp: 等其它协议（Windows 盘符路径不算协议）
    is_windows_drive = bool(re.match(r"^[A-Za-z]:[\\/]", cleaned_src))
    if not is_windows_drive and re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*:", cleaned_src):
        ctx.warnings.append(f"不支持的图片地址协议：{cleaned_src[:80]}（仅支持本地图片文件）")
        return f'<span style="color: #c0392b; font-size: 14px;">[图片地址不受支持：{alt_label}]</span>'

    if not ctx.embed_images:
        if _locate_local_image(cleaned_src, ctx) is None:
            ctx.warnings.append(f"本地图片未找到：{cleaned_src}（已保留原路径；可加 --embed-images 内嵌）")
        return f'<img src="{_escape_html(cleaned_src)}" alt="{alt_attr}" style="{IMAGE_STYLE}">'

    path = _locate_local_image(cleaned_src, ctx)
    placeholder = f'<span style="color: #c0392b; font-size: 14px;">[图片缺失：{alt_label}，请检查本地文件]</span>'
    if path is None:
        ctx.warnings.append(f"找不到本地图片：{cleaned_src}（已用文字占位，未写入本地路径）")
        return placeholder
    mime = _IMAGE_MIME.get(path.suffix.lower())
    if mime is None:
        ctx.warnings.append(f"不支持的图片格式：{path.name}（仅支持 png/jpg/jpeg/gif/webp/bmp）")
        return placeholder
    try:
        data = path.read_bytes()
    except OSError as exc:
        ctx.warnings.append(f"读取图片失败：{path.name}（{exc}）")
        return placeholder
    if len(data) > 4 * 1024 * 1024:
        ctx.warnings.append(f"图片 {path.name} 超过 4MB，内嵌后 HTML 会较大")
    encoded = base64.b64encode(data).decode("ascii")
    ctx.embedded_images += 1
    return f'<img src="data:{mime};base64,{encoded}" alt="{alt_attr}" style="{IMAGE_STYLE}">'


def _restore_tokens(text: str, tokens: List[str]) -> str:
    """把占位符换回真实 HTML；循环多次以支持嵌套（例如带行内代码的链接文字）。"""
    for _ in range(len(tokens) + 2):
        if "\x00" not in text:
            break
        text = TOKEN_RE.sub(lambda m: tokens[int(m.group(1))], text)
    return text


def _render_inline(text: str, ctx: RenderContext, tokens: Optional[List[str]] = None, depth: int = 0) -> str:
    """行内解析：先保护代码/图片/链接，再做 HTML 转义，最后套用强调样式。"""
    own = tokens is None
    if tokens is None:
        tokens = []
    if depth > 6:  # 防御异常深的嵌套
        return _escape_html(text)

    def stash(html_piece: str) -> str:
        tokens.append(html_piece)  # type: ignore[union-attr]
        return f"\x00{len(tokens) - 1}\x00"

    def code_repl(match: "re.Match[str]") -> str:
        content = match.group(2).replace("\n", " ")
        if content.startswith(" ") and content.endswith(" ") and content.strip():
            content = content[1:-1]
        return stash(f'<code style="{CODE_STYLE}">{_escape_html(content)}</code>')

    text = CODE_RE.sub(code_repl, text)

    def image_repl(match: "re.Match[str]") -> str:
        return stash(_image_tag(match.group(2), match.group(1), ctx))

    text = IMAGE_RE.sub(image_repl, text)

    def link_repl(match: "re.Match[str]") -> str:
        label, url = match.group(1), match.group(2).strip()
        label_html = _render_inline(label, ctx, tokens=tokens, depth=depth + 1)
        # 公众号正文的站外链接不可点击，这里直接显示「文字（网址）」，避免误以为能跳转
        return stash(
            f'<span style="color: #576b95;">{label_html}</span>'
            f'<span style="color: #8f959e; font-size: 13px; word-break: break-all;">（{_escape_html(url)}）</span>'
        )

    text = LINK_RE.sub(link_repl, text)

    rendered = _escape_html(text).replace("\n", "<br>")

    def wrap_tag(opening: str, closing: str) -> Callable[["re.Match[str]"], str]:
        def repl(match: "re.Match[str]") -> str:
            return opening + match.group(1) + closing

        return repl

    rendered = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", wrap_tag(DEL_OPEN, "</del>"), rendered, flags=re.S)
    rendered = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", wrap_tag(STRONG_OPEN, "</strong>"), rendered, flags=re.S)
    rendered = re.sub(
        r"(?<![A-Za-z0-9_])__(?=\S)(.+?)(?<=\S)__(?![A-Za-z0-9_])",
        wrap_tag(STRONG_OPEN, "</strong>"),
        rendered,
        flags=re.S,
    )
    rendered = re.sub(
        r"(?<!\*)\*(?![\s*])(.+?)(?<![\s*])\*(?!\*)", wrap_tag(EM_OPEN, "</em>"), rendered, flags=re.S
    )
    rendered = re.sub(
        r"(?<![A-Za-z0-9_])_(?![\s_])(.+?)(?<![\s_])_(?![A-Za-z0-9_])",
        wrap_tag(EM_OPEN, "</em>"),
        rendered,
        flags=re.S,
    )
    return _restore_tokens(rendered, tokens) if own else rendered


def _para_style(compact: bool) -> str:
    if compact:
        return (
            "margin: 0 0 8px; line-height: 1.8; font-size: 15px; color: #52575d; "
            "letter-spacing: 0.3px; text-align: justify; word-break: break-word;"
        )
    return (
        "margin: 0 0 18px; line-height: 1.8; font-size: 16px; color: #333333; "
        "letter-spacing: 0.3px; text-align: justify; word-break: break-word;"
    )


def _heading_html(level: int, raw_text: str, ctx: RenderContext) -> str:
    text = _strip_closing_hashes(raw_text)
    inner = _render_inline(text, ctx)
    if level == 1:
        style = (
            "margin: 34px 0 16px; padding-bottom: 10px; border-bottom: 1px solid #e5e7eb; "
            "font-size: 24px; font-weight: bold; line-height: 1.45; color: #1f2328;"
        )
    elif level == 2:
        style = (
            "margin: 32px 0 14px; padding-left: 12px; border-left: 4px solid #2f6fed; "
            "font-size: 22px; font-weight: bold; line-height: 1.45; color: #1f2328;"
        )
    elif level == 3:
        style = "margin: 26px 0 12px; font-size: 19px; font-weight: bold; line-height: 1.5; color: #1f2328;"
    else:
        style = "margin: 22px 0 10px; font-size: 17px; font-weight: bold; line-height: 1.5; color: #1f2328;"
    tag = f"h{max(1, min(level, 6))}"
    return f'<{tag} style="{style}">{inner}</{tag}>'


def _starts_block(line: str) -> bool:
    return bool(
        FENCE_RE.match(line)
        or HEADING_RE.match(line)
        or HR_RE.match(line)
        or QUOTE_RE.match(line)
        or UL_RE.match(line)
        or OL_RE.match(line)
    )


def _render_blocks(lines: List[str], ctx: RenderContext, compact: bool = False) -> List[str]:
    out: List[str] = []
    i, n = 0, len(lines)
    para_style = _para_style(compact)

    while i < n:
        line = lines[i]

        if not line.strip():
            i += 1
            continue

        # 围栏代码块（``` 或 ~~~）
        fence = FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)
            fence_char, fence_len = marker[0], len(marker)
            i += 1
            code_lines: List[str] = []
            closed = False
            while i < n:
                close = FENCE_CLOSE_RE.match(lines[i])
                if close and close.group(1)[0] == fence_char and len(close.group(1)) >= fence_len:
                    closed = True
                    i += 1
                    break
                code_lines.append(lines[i])
                i += 1
            if not closed:
                ctx.warnings.append("代码块没有闭合（缺少结尾的 ``` 或 ~~~），已按代码块渲染到文末")
            code = _escape_html("\n".join(code_lines))
            out.append(
                '<pre style="margin: 0 0 18px; padding: 14px 16px; background-color: #f6f8fa; '
                "border-radius: 8px; overflow-x: auto; font-size: 13px; line-height: 1.65; "
                'color: #24292f; white-space: pre-wrap; word-break: break-all;">'
                f'<code style="font-family: Consolas, Menlo, monospace; font-size: 13px;">{code}</code></pre>'
            )
            continue

        # 标题
        heading = HEADING_RE.match(line)
        if heading:
            out.append(_heading_html(len(heading.group(1)), heading.group(2), ctx))
            i += 1
            continue

        # 分隔线（要在列表之前判断，避免把 *** / --- 当成列表）
        if HR_RE.match(line):
            out.append('<hr style="margin: 28px 0; border: none; border-top: 1px solid #e5e7eb; height: 0;">')
            i += 1
            continue

        # 引用（可包含多行、多个段落）
        if QUOTE_RE.match(line):
            quote_lines: List[str] = []
            while i < n:
                q = QUOTE_RE.match(lines[i])
                if not q:
                    break
                quote_lines.append(q.group(1))
                i += 1
            inner = "\n".join(_render_blocks(quote_lines, ctx, compact=True))
            if inner:
                out.append(
                    '<blockquote style="margin: 0 0 20px; padding: 14px 18px; border-left: 4px solid #2f6fed; '
                    "background-color: #f6f8fa; color: #52575d; border-radius: 0 8px 8px 0; "
                    'box-sizing: border-box;">' + inner + "</blockquote>"
                )
            continue

        # 有序 / 无序列表：全部输出成带纯文本序号的 <p>，不生成 ul/ol/li，
        # 这样粘贴到公众号编辑器时不会被自动套用列表样式或打乱编号。
        mu, mo = UL_RE.match(line), OL_RE.match(line)
        if mu or mo:
            while i < n and lines[i].strip():
                mu, mo = UL_RE.match(lines[i]), OL_RE.match(lines[i])
                if not mu and not mo:
                    break
                if mo:
                    indent_raw, number, content = mo.group(1), mo.group(2), mo.group(3)
                    ordered = True
                else:
                    indent_raw, number, content = mu.group(1), "", mu.group(2)
                    ordered = False
                indent_count = len(indent_raw.expandtabs(4))
                # 每缩进 2 个空格算一层（最多展示 4 层缩进）
                depth = min(indent_count // 2, 4)
                if compact:
                    font_size, margin_bottom, step, marker_indent = 15, 6, 18, (26 if ordered else 20)
                else:
                    font_size, margin_bottom, step, marker_indent = 16, 10, 22, (28 if ordered else 22)
                marker_text = _escape_html(f"{number}." if ordered else "•")
                marker_html = f'<span style="color: #2f6fed; font-weight: bold;">{marker_text}</span>&nbsp;'
                style = (
                    f"margin: 0 0 {margin_bottom}px; padding-left: {depth * step + marker_indent}px; "
                    f"text-indent: -{marker_indent}px; line-height: 1.8; font-size: {font_size}px; "
                    f"color: {'#52575d' if compact else '#333333'}; letter-spacing: 0.3px; word-break: break-word;"
                )
                out.append(f'<p style="{style}">{marker_html}{_render_inline(content, ctx)}</p>')
                i += 1
            continue

        # 普通段落：连续非空、且不以其它块级语法开头的行
        para: List[str] = []
        while i < n and lines[i].strip():
            if para and _starts_block(lines[i]):
                break
            para.append(lines[i])
            i += 1
        raw = "\n".join(para).strip()
        if IMAGE_RE.fullmatch(raw):
            out.append(
                f'<p style="margin: 18px 0; text-align: center; line-height: 0;">{_render_inline(raw, ctx)}</p>'
            )
        else:
            out.append(f'<p style="{para_style}">{_render_inline(raw, ctx)}</p>')

    return out


def _article_header_html(meta: Dict[str, str]) -> str:
    title = meta.get("title", "").strip()
    if not title:
        return ""
    parts: List[str] = []
    tag = meta.get("tag", "").strip().lstrip("#").strip()
    if tag:
        parts.append(
            '<p style="margin: 0 0 10px; font-size: 13px; line-height: 1.6; color: #2f6fed; '
            f'font-weight: bold; letter-spacing: 1px;">{_escape_html(tag)}</p>'
        )
    parts.append(
        '<h1 style="margin: 0 0 10px; font-size: 26px; line-height: 1.45; font-weight: bold; '
        f'color: #1f2328; letter-spacing: 0.3px;">{_escape_html(title)}</h1>'
    )
    subtitle = meta.get("subtitle", "").strip()
    if subtitle:
        parts.append(
            f'<p style="margin: 0; font-size: 15px; line-height: 1.7; color: {TEXT_MUTED};">{_escape_html(subtitle)}</p>'
        )
    parts.append('<hr style="margin: 20px 0 28px; border: none; border-top: 1px solid #e5e7eb; height: 0;">')
    return "\n".join(parts)


def convert_markdown(
    text: str, ctx: Optional[RenderContext] = None, fallback_title: Optional[str] = None
) -> Tuple[str, Dict[str, object]]:
    """把 Markdown / 纯文本转成完整 HTML 文档，返回 (html, info)。"""
    if ctx is None:
        ctx = RenderContext()
    text = _normalize_newlines(text).replace("\x00", "")
    meta, body, _ = split_frontmatter(text)
    fallback = fallback_title or "未命名文章"
    body_title = first_h1(body)
    doc_title = meta.get("title", "").strip() or body_title or fallback

    first_nonempty = next((ln for ln in body.splitlines() if ln.strip()), "")
    starts_with_h1 = bool(re.match(r"^[ \t]{0,3}#[ \t]+", first_nonempty))

    header_html = _article_header_html(meta) if meta.get("title", "").strip() and not starts_with_h1 else ""
    body_html = "\n".join(_render_blocks(body.splitlines(), ctx))

    parts = [
        "<!DOCTYPE html>",
        '<html lang="zh-CN">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_escape_html(doc_title)}</title>",
        "</head>",
        '<body style="margin: 0; padding: 24px 12px; background-color: #f2f3f5;">',
        "<!-- 本文件由 content_kit.py 在本地离线生成；在浏览器打开后全选复制，粘贴到公众号编辑器即可。 -->",
        '<section style="max-width: 677px; margin: 0 auto; padding: 28px 22px 34px; background-color: #ffffff; '
        'border-radius: 10px; box-sizing: border-box;">',
    ]
    if header_html:
        parts.append(header_html)
    if body_html:
        parts.append(body_html)
    parts += ["</section>", "</body>", "</html>", ""]
    doc = "\n".join(parts)

    info: Dict[str, object] = {
        "title": doc_title,
        "meta": meta,
        "has_header": bool(header_html),
        "embedded_images": ctx.embedded_images,
        "chars": len(re.sub(r"\s+", "", body)),
    }
    return doc, info


# ============================================================================
# 二、封面生成
# ============================================================================

THEMES: Dict[str, Dict[str, object]] = {
    "midnight": {
        "name": "午夜蓝紫",
        "top": (12, 18, 46),
        "mid": (34, 30, 92),
        "bottom": (72, 32, 118),
        "glow_a": (66, 130, 255),
        "glow_b": (176, 88, 255),
        "ring": (150, 178, 255),
        "accent": (150, 190, 255),
        "title": (255, 255, 255),
        "subtitle": (200, 208, 232),
        "tag_fill": (120, 150, 255, 58),
        "tag_border": (150, 178, 255, 160),
        "tag_text": (222, 232, 255),
    },
    "ember": {
        "name": "余烬暖橙",
        "top": (26, 12, 20),
        "mid": (72, 24, 30),
        "bottom": (128, 52, 24),
        "glow_a": (255, 110, 64),
        "glow_b": (255, 190, 96),
        "ring": (255, 190, 140),
        "accent": (255, 196, 140),
        "title": (255, 248, 240),
        "subtitle": (244, 214, 196),
        "tag_fill": (255, 150, 90, 54),
        "tag_border": (255, 190, 140, 160),
        "tag_text": (255, 232, 212),
    },
    "forest": {
        "name": "森野墨绿",
        "top": (6, 22, 28),
        "mid": (14, 52, 56),
        "bottom": (20, 88, 74),
        "glow_a": (40, 190, 150),
        "glow_b": (120, 210, 130),
        "ring": (130, 225, 190),
        "accent": (150, 232, 200),
        "title": (244, 255, 250),
        "subtitle": (190, 226, 214),
        "tag_fill": (70, 200, 160, 52),
        "tag_border": (120, 230, 190, 150),
        "tag_text": (216, 250, 236),
    },
}

# 三种版式的排版规格（像素）。
# 标题字号从 title_max 自动缩到 title_min；仍放不下就明确报错，不截断文字。
COVER_SPECS: Dict[str, Dict[str, object]] = {
    "wechat": {
        "filename": "wechat-cover.png",
        "label": "公众号横版 2.35:1",
        "width": 900,
        "height": 383,
        "pad_x": 64,
        "pad_top": 42,
        "pad_bottom": 38,
        "safe_bottom": 0,
        "title_max": 52,
        "title_min": 36,
        "title_lh": 1.32,
        "title_max_lines": 3,
        "sub_size": 22,
        "sub_min": 16,
        "sub_lh": 1.55,
        "sub_max_lines": 2,
        "sub_gap": 14,
        "tag_size": 20,
        "tag_h": 36,
        "tag_pad_x": 16,
        "tag_gap": 22,
        "text_ratio": 0.78,
        "anchor": 0.5,
    },
    "square": {
        "filename": "square-cover.png",
        "label": "方版 1:1",
        "width": 900,
        "height": 900,
        "pad_x": 72,
        "pad_top": 72,
        "pad_bottom": 72,
        "safe_bottom": 0,
        "title_max": 70,
        "title_min": 44,
        "title_lh": 1.32,
        "title_max_lines": 4,
        "sub_size": 30,
        "sub_min": 22,
        "sub_lh": 1.55,
        "sub_max_lines": 3,
        "sub_gap": 22,
        "tag_size": 24,
        "tag_h": 44,
        "tag_pad_x": 20,
        "tag_gap": 34,
        "text_ratio": 0.84,
        "anchor": 0.42,
    },
    "xhs": {
        "filename": "xhs-cover.png",
        "label": "竖版 3:4",
        "width": 1080,
        "height": 1440,
        "pad_x": 88,
        "pad_top": 104,
        "pad_bottom": 0,
        "safe_bottom": 240,
        "title_max": 116,
        "title_min": 60,
        "title_lh": 1.32,
        "title_max_lines": 5,
        "sub_size": 42,
        "sub_min": 30,
        "sub_lh": 1.55,
        "sub_max_lines": 3,
        "sub_gap": 34,
        "tag_size": 30,
        "tag_h": 56,
        "tag_pad_x": 24,
        "tag_gap": 58,
        "text_ratio": 0.86,
        "anchor": 0.34,
    },
}

_NO_LINE_START = set("，。、；：？！）》」』】〕〉…—～·,.!?;:%)]}»”’")
_NO_LINE_END = set("（《「『【〔〈([{«“‘")
_ASCII_WORD_RE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_+\-.#/'’]*")


def _require_pillow() -> None:
    if Image is None:
        raise KitError("缺少 Pillow，无法生成封面。请先执行：pip install -r requirements.txt")


def _win_fonts_dir() -> Path:
    return Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"


def _font_candidates(style: str) -> Tuple[List[Path], List[Path]]:
    """返回 (候选中文字体列表, 候选 DejaVu 回退列表)。"""
    win = _win_fonts_dir()
    linux_cjk = [
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc"),
        Path("/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        Path("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"),
        Path("/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc"),
        Path("/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf"),
    ]
    mac_cjk = [
        Path("/System/Library/Fonts/PingFang.ttc"),
        Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
        Path("/System/Library/Fonts/STHeiti Medium.ttc"),
        Path("/System/Library/Fonts/Supplemental/Songti.ttc"),
        Path("/Library/Fonts/Arial Unicode.ttf"),
    ]
    if style == "bold":
        windows = [win / "msyhbd.ttc", win / "msyh.ttc", win / "simhei.ttf", win / "Dengb.ttf", win / "simsun.ttc"]
        cjk = windows + linux_cjk + mac_cjk
        dejavu = [
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
            Path("/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf"),
            Path("/usr/local/share/fonts/DejaVuSans-Bold.ttf"),
        ]
    else:
        windows = [win / "msyh.ttc", win / "simhei.ttf", win / "Deng.ttf", win / "simsun.ttc"]
        cjk = windows + linux_cjk + mac_cjk
        dejavu = [
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
            Path("/usr/share/fonts/dejavu/DejaVuSans.ttf"),
            Path("/usr/local/share/fonts/DejaVuSans.ttf"),
        ]
    return cjk, dejavu


class FontBook:
    """按字号缓存字体；优先 :file:`msyhbd.ttc` / :file:`msyh.ttc` / :file:`simhei.ttf` 等系统中文字体。"""

    def __init__(self, custom_path: Optional[str] = None, on_warn: Optional[Callable[[str], None]] = None):
        _require_pillow()
        self.on_warn = on_warn
        env_font = os.environ.get("CONTENT_KIT_FONT")
        chosen = custom_path or env_font
        self.custom: Optional[Path] = Path(chosen).expanduser() if chosen else None
        if self.custom is not None and not self.custom.is_file():
            raise KitError(f"找不到指定的字体文件：{chosen}")
        self._styles: Dict[str, Tuple[Optional[Path], bool]] = {}
        self._cache: Dict[Tuple[str, int], object] = {}
        self._warned_fallback = False

    def _warn(self, message: str) -> None:
        if self.on_warn is not None:
            self.on_warn(message)

    def _resolve(self, style: str) -> Tuple[Optional[Path], bool]:
        if style in self._styles:
            return self._styles[style]
        if self.custom is not None:
            result: Tuple[Optional[Path], bool] = (self.custom, True)
        else:
            cjk, fallback = _font_candidates(style)
            found = next((p for p in cjk if p.is_file()), None)
            if found is not None:
                result = (found, True)
            else:
                alt = next((p for p in fallback if p.is_file()), None)
                result = (alt, False)
                if not self._warned_fallback:
                    self._warned_fallback = True
                    target = str(alt) if alt is not None else "Pillow 默认字体"
                    self._warn(
                        "未找到可用的中文字体，已回退到 " + target + "；中文可能显示为方块。"
                        "可用 --font 指定本机中文字体文件（例如 msyh.ttc 或 simhei.ttf）。"
                    )
        self._styles[style] = result
        return result

    def get(self, style: str, size: int):
        key = (style, size)
        if key in self._cache:
            return self._cache[key]
        path, _is_cjk = self._resolve(style)
        if path is not None:
            try:
                font = ImageFont.truetype(str(path), size=size)
            except Exception as exc:
                raise CoverError(f"字体加载失败：{path.name}（{exc}）")
        else:
            try:
                font = ImageFont.load_default(size=size)
            except TypeError:  # Pillow < 10.1 不支持 size 参数
                font = ImageFont.load_default()
        self._cache[key] = font
        return font


def _normalize_copy(text: str) -> str:
    """清理零宽字符与首尾空白，保留换行（用于硬换行）并折叠行内连续空格。"""
    text = text.replace("\u200b", "").replace("\ufeff", "").replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t\u3000]+", " ", ln).strip() for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln)


def _tokenize_for_wrap(paragraph: str) -> List[str]:
    """中文按字拆（每字都是换行点），英文/数字按词拆，避免把英文单词拦腰截断。"""
    tokens: List[str] = []
    i, n = 0, len(paragraph)
    while i < n:
        ch = paragraph[i]
        if ch in " \t\u3000":
            j = i + 1
            while j < n and paragraph[j] in " \t\u3000":
                j += 1
            tokens.append(" ")
            i = j
            continue
        match = _ASCII_WORD_RE.match(paragraph, i)
        if match and match.end() > i:
            tokens.append(match.group(0))
            i = match.end()
            continue
        tokens.append(ch)
        i += 1
    return tokens


def wrap_text(text: str, font, max_width: float) -> List[str]:
    """按像素宽度自动换行，返回每行文字（不含行尾空格）。支持显式换行符分段。"""
    lines: List[str] = []
    for paragraph in text.split("\n"):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        paragraph_lines: List[str] = []
        current = ""
        for token in _tokenize_for_wrap(paragraph):
            if token == " ":
                if current:
                    current += " "
                continue
            if not current:
                current = token
                continue
            candidate = current + token
            if font.getlength(candidate.rstrip()) <= max_width:
                current = candidate
                continue
            if token in _NO_LINE_START:
                # 行首禁则：标点不另起一行，允许轻微悬挂，稍后由字号适配吸收
                current = candidate
                continue
            trimmed = current.rstrip()
            carry = ""
            while trimmed and trimmed[-1] in _NO_LINE_END:
                carry = trimmed[-1] + carry
                trimmed = trimmed[:-1]
            if not trimmed:
                current = candidate
                continue
            paragraph_lines.append(trimmed)
            current = (carry + token).lstrip()
        if current.strip():
            paragraph_lines.append(current.rstrip())
        # 避免段末孤字（例如最后一行只剩一个汉字）：从上一行末尾借字过来
        if len(paragraph_lines) >= 2:
            threshold = max_width * 0.30
            for _ in range(6):
                last, prev = paragraph_lines[-1], paragraph_lines[-2]
                if not last or len(prev) <= 1 or font.getlength(last) >= threshold:
                    break
                ch = prev[-1]
                # 只移动汉字，避免拆开英文单词或把标点挪到行首
                if not ("\u4e00" <= ch <= "\u9fff"):
                    break
                shorter_prev = prev[:-1].rstrip()
                if not shorter_prev or font.getlength(shorter_prev) < max_width * 0.45:
                    break
                paragraph_lines[-2] = shorter_prev
                paragraph_lines[-1] = ch + last
        lines.extend(paragraph_lines)
    return lines


def _size_range(hi: int, lo: int, step: int = 2) -> List[int]:
    values = list(range(hi, lo - 1, -step))
    if not values or values[-1] != lo:
        values.append(lo)
    return values


def _fit_layout(title: str, subtitle: str, spec: Dict[str, object], fonts: FontBook) -> Dict[str, object]:
    """联合选择标题/副标题字号，保证：每行不超宽、不超行数、整体不超出可用高度。"""
    width = int(spec["width"])
    height = int(spec["height"])
    pad_x = int(spec["pad_x"])
    max_w = (width - 2 * pad_x) * float(spec["text_ratio"])
    zone_top = int(spec["pad_top"]) + int(spec["tag_h"]) + int(spec["tag_gap"])
    zone_bottom = height - int(spec["pad_bottom"]) - int(spec["safe_bottom"])
    zone_h = zone_bottom - zone_top
    if zone_h <= 0:
        raise CoverError("排版区域高度不足，请检查封面规格")

    # 标点悬挂最多允许半个字宽的溢出；因 text_ratio 留了边距，实际不会越出画布
    def width_ok(font, lines: List[str], size: int) -> bool:
        return max(font.getlength(line) for line in lines) <= max_w + 0.5 * size

    for title_size in _size_range(int(spec["title_max"]), int(spec["title_min"])):
        title_font = fonts.get("bold", title_size)
        title_lines = wrap_text(title, title_font, max_w)
        if not title_lines or len(title_lines) > int(spec["title_max_lines"]) or not width_ok(title_font, title_lines, title_size):
            continue
        title_line_h = int(round(title_size * float(spec["title_lh"])))
        title_h = title_line_h * len(title_lines)
        if title_h > zone_h:
            continue
        if not subtitle:
            return {
                "title_font": title_font,
                "title_size": title_size,
                "title_lines": title_lines,
                "title_line_h": title_line_h,
                "title_h": title_h,
                "subtitle_font": None,
                "subtitle_size": 0,
                "subtitle_lines": [],
                "subtitle_line_h": 0,
                "subtitle_h": 0,
                "sub_gap": 0,
                "max_w": max_w,
                "zone_top": zone_top,
                "zone_bottom": zone_bottom,
                "zone_h": zone_h,
            }
        for sub_size in _size_range(int(spec["sub_size"]), int(spec["sub_min"])):
            sub_font = fonts.get("regular", sub_size)
            sub_lines = wrap_text(subtitle, sub_font, max_w)
            if not sub_lines or len(sub_lines) > int(spec["sub_max_lines"]) or not width_ok(sub_font, sub_lines, sub_size):
                continue
            sub_line_h = int(round(sub_size * float(spec["sub_lh"])))
            sub_h = sub_line_h * len(sub_lines)
            sub_gap = int(spec["sub_gap"])
            if title_h + sub_gap + sub_h > zone_h:
                continue
            return {
                "title_font": title_font,
                "title_size": title_size,
                "title_lines": title_lines,
                "title_line_h": title_line_h,
                "title_h": title_h,
                "subtitle_font": sub_font,
                "subtitle_size": sub_size,
                "subtitle_lines": sub_lines,
                "subtitle_line_h": sub_line_h,
                "subtitle_h": sub_h,
                "sub_gap": sub_gap,
                "max_w": max_w,
                "zone_top": zone_top,
                "zone_bottom": zone_bottom,
                "zone_h": zone_h,
            }
    raise CoverError(
        "标题或副标题过长：在最小字号下仍无法在画布内完整显示。"
        "请精简文字（工具不会截断标题，也不会输出残缺的封面）。"
    )


def _fit_tag(tag: str, fonts: FontBook, max_width: float, base_size: int, pad_x: int) -> Tuple[str, object, int, int]:
    """适配栏目标签胶囊；极长标签会缩字号，仍放不下才加省略号（仅装饰性标签）。"""
    text = tag.strip()
    chosen_size = 12
    chosen_font = fonts.get("bold", chosen_size)
    for size in _size_range(base_size, 12):
        font = fonts.get("bold", size)
        if font.getlength(text) + 2 * pad_x <= max_width:
            chosen_size, chosen_font = size, font
            break
    if chosen_font.getlength(text) + 2 * pad_x > max_width:
        while len(text) > 1 and chosen_font.getlength(text + "…") + 2 * pad_x > max_width:
            text = text[:-1]
        text = text + "…"
    pill_w = int(round(chosen_font.getlength(text) + 2 * pad_x))
    return text, chosen_font, chosen_size, pill_w


def _lerp_color(a: Sequence[int], b: Sequence[int], t: float) -> Tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(round(a[0] + (b[0] - a[0]) * t)),
        int(round(a[1] + (b[1] - a[1]) * t)),
        int(round(a[2] + (b[2] - a[2]) * t)),
    )


def _gradient_background(width: int, height: int, colors: Dict[str, object], kind: str):
    """深色渐变 + 柔光斑 + 细线圆环，全部由 Pillow 在本地绘制。"""
    top, mid, bottom = colors["top"], colors["mid"], colors["bottom"]
    base = Image.new("RGB", (width, height))
    draw = ImageDraw.Draw(base)
    for y in range(height):
        t = y / max(1, height - 1)
        if t < 0.5:
            color = _lerp_color(top, mid, t / 0.5)  # type: ignore[arg-type]
        else:
            color = _lerp_color(mid, bottom, (t - 0.5) / 0.5)  # type: ignore[arg-type]
        draw.line([(0, y), (width, y)], fill=color)

    # 低分辨率画柔光斑再放大，速度快且过渡自然
    gw, gh = max(1, width // 5), max(1, height // 5)
    glow = Image.new("RGBA", (gw, gh), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)

    def blob(cx: float, cy: float, rx: float, ry: float, color, alpha: int) -> None:
        box = [((cx - rx) * gw, (cy - ry) * gh), ((cx + rx) * gw, (cy + ry) * gh)]
        gd.ellipse(box, fill=(int(color[0]), int(color[1]), int(color[2]), alpha))

    ga, gb = colors["glow_a"], colors["glow_b"]
    if kind == "wechat":
        blob(0.93, 0.06, 0.30, 0.72, ga, 112)
        blob(0.56, 1.06, 0.34, 0.55, gb, 72)
        blob(0.06, -0.10, 0.22, 0.62, ga, 42)
    elif kind == "square":
        blob(0.86, 0.10, 0.40, 0.42, ga, 104)
        blob(0.08, 0.96, 0.42, 0.40, gb, 72)
        blob(0.96, 0.80, 0.24, 0.24, ga, 58)
    else:
        blob(0.90, 0.08, 0.50, 0.38, ga, 108)
        blob(0.04, 0.86, 0.46, 0.36, gb, 68)
        blob(0.55, 1.06, 0.42, 0.32, ga, 48)
    glow = glow.resize((width, height), Image.Resampling.BICUBIC)
    glow = glow.filter(ImageFilter.GaussianBlur(radius=max(6, int(width * 0.025))))
    background = Image.alpha_composite(base.convert("RGBA"), glow)

    # 装饰层：细线圆环 + 小圆点（不含任何二维码、平台 Logo）
    deco = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    dd = ImageDraw.Draw(deco)
    ring = tuple(colors["ring"])  # type: ignore[arg-type]
    accent = tuple(colors["accent"])  # type: ignore[arg-type]

    def circle(cx: float, cy: float, radius: float, alpha: int, line_width: int) -> None:
        dd.ellipse(
            [(cx - radius, cy - radius), (cx + radius, cy + radius)],
            outline=ring + (alpha,),
            width=line_width,
        )

    def dot(cx: float, cy: float, radius: float, alpha: int) -> None:
        dd.ellipse([(cx - radius, cy - radius), (cx + radius, cy + radius)], fill=accent + (alpha,))

    if kind == "wechat":
        cx, cy = width * 0.985, height * 0.34
        circle(cx, cy, height * 0.62, 44, 2)
        circle(cx, cy, height * 0.44, 30, 2)
        dot(width * 0.915, height * 0.79, 4.5, 190)
        dot(width * 0.892, height * 0.79, 2.2, 120)
    elif kind == "square":
        cx, cy = width * 0.95, height * 0.02
        circle(cx, cy, width * 0.30, 42, 3)
        circle(cx, cy, width * 0.21, 30, 2)
        circle(width * 0.97, height * 0.94, width * 0.26, 34, 3)
        dot(width * 0.80, height * 0.062, 5.5, 190)
    else:
        circle(width * 0.98, height * 0.97, width * 0.46, 38, 3)
        circle(width * 0.98, height * 0.97, width * 0.345, 30, 3)
        circle(width * 0.98, height * 0.97, width * 0.245, 24, 2)
        circle(width * 1.0, height * 0.075, width * 0.25, 28, 2)
        dot(width * 0.905, height * 0.345, 6.0, 180)
        dot(width * 0.882, height * 0.82, 4.0, 150)

    background = Image.alpha_composite(background, deco)
    return background.convert("RGB")


def render_cover(
    kind: str,
    title: str,
    subtitle: str = "",
    tag: str = "",
    theme: str = "midnight",
    fonts: Optional[FontBook] = None,
) -> "Image.Image":
    """渲染一张封面并返回 Pillow Image。kind: wechat / square / xhs。"""
    _require_pillow()
    if kind not in COVER_SPECS:
        raise KitError(f"未知封面版式：{kind}（可选：{' / '.join(COVER_SPECS)}）")
    if theme not in THEMES:
        raise KitError(f"未知配色主题：{theme}（可选：{' / '.join(THEMES)}）")
    fonts = fonts or FontBook()
    spec = COVER_SPECS[kind]
    colors = THEMES[theme]
    width, height = int(spec["width"]), int(spec["height"])

    title = _normalize_copy(title)
    subtitle = _normalize_copy(subtitle)
    tag = _normalize_copy(tag).replace("\n", " ")
    if not title:
        raise CoverError("标题不能为空")

    layout = _fit_layout(title, subtitle, spec, fonts)
    image = _gradient_background(width, height, colors, kind)
    draw = ImageDraw.Draw(image)

    pad_x, pad_top = int(spec["pad_x"]), int(spec["pad_top"])
    tag_h = int(spec["tag_h"])

    # 栏目标签胶囊：先画底（叠加层）再写字，保证文字清晰
    if tag:
        tag_text, tag_font, _tag_size, pill_w = _fit_tag(
            tag, fonts, width - 2 * pad_x, int(spec["tag_size"]), int(spec["tag_pad_x"])
        )
        overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        od.rounded_rectangle(
            [(pad_x, pad_top), (pad_x + pill_w, pad_top + tag_h)],
            radius=tag_h // 2,
            fill=tuple(colors["tag_fill"]),  # type: ignore[arg-type]
            outline=tuple(colors["tag_border"]),  # type: ignore[arg-type]
            width=2,
        )
        image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
        draw = ImageDraw.Draw(image)
        draw.text(
            (pad_x + pill_w / 2, pad_top + tag_h / 2 - 1),
            tag_text,
            font=tag_font,
            fill=tuple(colors["tag_text"]),  # type: ignore[arg-type]
            anchor="mm",
        )
    zone_top, zone_h = int(layout["zone_top"]), int(layout["zone_h"])
    block_h = int(layout["title_h"]) + (
        int(layout["sub_gap"]) + int(layout["subtitle_h"]) if layout["subtitle_lines"] else 0
    )
    y_title = zone_top + int(round(max(0.0, (zone_h - block_h) * float(spec["anchor"]))))
    title_fill = tuple(colors["title"])
    for idx, line in enumerate(layout["title_lines"]):  # type: ignore[arg-type]
        draw.text(
            (pad_x, y_title + idx * int(layout["title_line_h"])),
            line,
            font=layout["title_font"],
            fill=title_fill,  # type: ignore[arg-type]
            anchor="la",
        )

    if layout["subtitle_lines"]:
        y_sub = y_title + int(layout["title_h"]) + int(layout["sub_gap"])
        subtitle_fill = tuple(colors["subtitle"])
        for idx, line in enumerate(layout["subtitle_lines"]):  # type: ignore[arg-type]
            draw.text(
                (pad_x, y_sub + idx * int(layout["subtitle_line_h"])),
                line,
                font=layout["subtitle_font"],
                fill=subtitle_fill,  # type: ignore[arg-type]
                anchor="la",
            )

    return image


def generate_covers(
    title: str,
    subtitle: str = "",
    tag: str = "",
    theme: str = "midnight",
    outdir: object = "output/covers",
    kinds: Optional[Sequence[str]] = None,
    fonts: Optional[FontBook] = None,
) -> List[Tuple[Path, Tuple[int, int]]]:
    """渲染并保存封面，全部成功后才落盘。返回 [(路径, (宽, 高)), ...]。"""
    _require_pillow()
    fonts = fonts or FontBook()
    chosen_kinds = list(kinds) if kinds is not None else ["wechat", "square", "xhs"]
    rendered = []
    for kind in chosen_kinds:
        if kind not in COVER_SPECS:
            raise KitError(f"未知封面版式：{kind}（可选：{' / '.join(COVER_SPECS)}）")
        image = render_cover(kind, title, subtitle, tag, theme, fonts)
        rendered.append((Path(outdir) / str(COVER_SPECS[kind]["filename"]), image))
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    results: List[Tuple[Path, Tuple[int, int]]] = []
    for path, image in rendered:
        image.save(path, format="PNG", optimize=True)
        results.append((path, image.size))
    return results


# ============================================================================
# 三、发布前检查（只提示，不阻断）
# ============================================================================

TITLE_LIMITS: Dict[str, int] = {"wechat": 20, "xhs": 20}
PLATFORM_LABELS: Dict[str, str] = {"wechat": "公众号", "xhs": "小红书"}

DEFAULT_FORBIDDEN_WORDS: Tuple[str, ...] = (
    "B站",
    "bilibili",
    "哔哩哔哩",
    "小红书",
    "抖音",
    "快手",
    "淘宝",
    "天猫",
    "京东",
    "拼多多",
    "微信",
    "公众号",
    "视频号",
    "微博",
    "知乎",
    "今日头条",
    "西瓜视频",
)

# 只吃 ASCII URL 字符，遇到中文文字或全角标点就停；结尾的英文标点再统一去掉
URL_SCAN_RE = re.compile(r"(?:https?://|www\.)[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+", re.I)
_URL_TRAILING = ".,;:!?)]}'\"。，；：！？、）】》」』…"


@dataclass
class Finding:
    location: str
    term: str


@dataclass
class CheckReport:
    title: Optional[str]
    title_len: int
    limits: Dict[str, int]
    over_limit: bool
    external_links: List[Finding] = field(default_factory=list)
    forbidden: List[Finding] = field(default_factory=list)
    words_scanned: int = 0
    html_checked: bool = False
    html_issues: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not (self.over_limit or self.external_links or self.forbidden or self.html_issues)


def _parse_words(raw: Optional[str]) -> List[str]:
    if not raw:
        return []
    parts = re.split(r"[,，\n]", raw)
    return list(dict.fromkeys(p.strip() for p in parts if p.strip()))


def _scan_terms(text: str, words: Sequence[str], location_for_line: Callable[[int], str]) -> Tuple[List[Finding], List[Finding]]:
    links: List[Finding] = []
    forbidden: List[Finding] = []
    lowered_words = [(w, w.lower()) for w in words if w]
    for lineno, line in enumerate(text.split("\n"), start=1):
        location = location_for_line(lineno)
        for match in URL_SCAN_RE.finditer(line):
            url = match.group(0)
            while url and url[-1] in _URL_TRAILING:
                url = url[:-1]
            if url:
                links.append(Finding(location=location, term=url))
        lowered_line = line.lower()
        for word, word_lower in lowered_words:
            if word_lower in lowered_line:
                count = lowered_line.count(word_lower)
                for _ in range(count):
                    forbidden.append(Finding(location=location, term=word))
    return links, forbidden


def check_copy(
    title: Optional[str],
    body: str = "",
    platform: str = "all",
    limit: Optional[int] = None,
    words: Optional[Sequence[str]] = None,
    extra_words: Optional[Sequence[str]] = None,
    html_issues: Optional[Sequence[str]] = None,
    html_checked: bool = False,
) -> CheckReport:
    """检查标题字数、外链、禁用词；返回结构化报告。风险只记录，不抛异常、不改文案。"""
    if platform not in ("all", "wechat", "xhs"):
        raise KitError(f"未知平台：{platform}")
    keys = ["wechat", "xhs"] if platform == "all" else [platform]
    if limit is not None and limit < 0:
        raise KitError("标题字数上限不能为负数")
    limits = {key: (limit if limit is not None else TITLE_LIMITS[key]) for key in keys}

    base_words = list(DEFAULT_FORBIDDEN_WORDS) if words is None else list(words)
    merged = list(dict.fromkeys(base_words + list(extra_words or [])))

    clean_title = title.strip() if title is not None else None
    if clean_title == "":
        clean_title = None
    title_len = len(clean_title) if clean_title is not None else 0
    over_limit = bool(clean_title is not None and any(title_len > lim for lim in limits.values()))

    links: List[Finding] = []
    forbidden: List[Finding] = []
    if clean_title is not None:
        t_links, t_words = _scan_terms(clean_title.replace("\n", " "), merged, lambda _lineno: "标题")
        links += t_links
        forbidden += t_words
    b_links, b_words = _scan_terms(body or "", merged, lambda lineno: f"正文第 {lineno} 行")
    links += b_links
    forbidden += b_words

    return CheckReport(
        title=clean_title,
        title_len=title_len,
        limits=limits,
        over_limit=over_limit,
        external_links=links,
        forbidden=forbidden,
        words_scanned=len(merged),
        html_checked=html_checked,
        html_issues=list(html_issues or []),
    )


def format_check_report(report: CheckReport) -> str:
    """把检查结果排成便于终端阅读的中文报告（全部只提示，不阻断）。"""
    lines: List[str] = []
    if report.title is not None:
        lines.append("标题字数检查")
        lines.append(f"  标题：{report.title}")
        lines.append(f"  字数：{report.title_len} 字")
        for key, lim in report.limits.items():
            status = "[超限]" if report.title_len > lim else "[OK]"
            lines.append(f"  - {PLATFORM_LABELS.get(key, key)}：{report.title_len} / {lim} 字  {status}")
        if report.over_limit:
            lines.append("  提示：标题超出上限，建议精简；仅提示，不阻断生成。")
    if report.title is not None:
        lines.append("")
    if report.title is not None or not report.html_checked:
        lines.append("风险扫描（仅提示，不阻断）")
        lines.append(f"  外链（http/https/www）：{len(report.external_links)} 处")
        for item in report.external_links:
            snippet = item.term if len(item.term) <= 70 else item.term[:67] + "..."
            lines.append(f"    - {item.location}：{snippet}")
        lines.append(f"  禁用词：{len(report.forbidden)} 处（当前词表 {report.words_scanned} 个）")
        for item in report.forbidden:
            lines.append(f"    - {item.location}：{item.term}")
    if report.html_checked:
        if report.html_issues:
            lines.append(f"HTML 标签闭合：发现 {len(report.html_issues)} 处问题")
            for issue in report.html_issues:
                lines.append(f"    - {issue}")
        else:
            lines.append("HTML 标签闭合：[OK] 全部正确闭合")
    return "\n".join(lines)


class _TagBalanceParser(HTMLParser):
    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: List[Tuple[str, int]] = []
        self.issues: List[str] = []
        self._closed = False

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() in self.VOID:
            return
        self.stack.append((tag.lower(), self.getpos()[0]))

    def handle_startendtag(self, tag: str, attrs) -> None:
        if tag.lower() in self.VOID:
            return
        # 自闭合的非空元素视为一对完整标签，不入栈

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.VOID:
            return
        if not self.stack:
            self.issues.append(f"第 {self.getpos()[0]} 行：多余的闭合标签 </{tag}>")
            return
        if self.stack[-1][0] == tag:
            self.stack.pop()
            return
        index = next((i for i in range(len(self.stack) - 1, -1, -1) if self.stack[i][0] == tag), None)
        if index is None:
            self.issues.append(f"第 {self.getpos()[0]} 行：闭合标签 </{tag}> 没有对应的开始标签")
            return
        while len(self.stack) - 1 > index:
            open_tag, open_line = self.stack.pop()
            self.issues.append(f"第 {open_line} 行：<{open_tag}> 未闭合（被第 {self.getpos()[0]} 行的 </{tag}> 提前关闭）")
        self.stack.pop()

    def close(self) -> None:
        if self._closed:
            return
        super().close()
        self._closed = True
        for tag, line in self.stack:
            self.issues.append(f"第 {line} 行：<{tag}> 未闭合")


def check_html_text(html_text: str) -> List[str]:
    """基础标签闭合检查：忽略注释与 void 标签（img/br/hr/meta 等）。"""
    parser = _TagBalanceParser()
    try:
        parser.feed(html_text or "")
        parser.close()
    except Exception as exc:  # HTMLParser 对极端输入的兜底
        parser.issues.append(f"HTML 解析异常：{exc}")
    return parser.issues


# ============================================================================
# 四、CLI 子命令实现
# ============================================================================


def _warn(message: str) -> None:
    print(f"[提示] {message}", file=sys.stderr)


def _cmd_format(args: argparse.Namespace) -> int:
    if args.input == "-":
        text = _read_stdin_text()
        source_dir = Path.cwd()
        fallback = "article"
    else:
        path = Path(args.input)
        if not path.is_file():
            raise KitError(f"找不到输入文件：{args.input}")
        text = _read_text(path)
        source_dir = path.resolve().parent
        fallback = path.stem
    output = Path(args.output)
    ctx = RenderContext(embed_images=bool(args.embed_images), source_dir=source_dir, output_dir=output.resolve().parent)
    doc, info = convert_markdown(text, ctx, fallback_title=fallback)
    _write_text(output, doc)
    for warning in ctx.warnings:
        _warn(warning)
    print(
        f"[OK] 已生成 {_display_path(output)}"
        f"（标题：{info['title']}；内嵌图片 {ctx.embedded_images} 张；正文字符约 {info['chars']}）"
    )
    return 0


def _cmd_cover(args: argparse.Namespace) -> int:
    meta: Dict[str, str] = {}
    body = ""
    if args.input:
        source = Path(args.input)
        if not source.is_file():
            raise KitError(f"找不到输入文件：{args.input}")
        meta, body, _ = split_frontmatter(_read_text(source))

    theme = (args.theme or meta.get("theme", "") or "midnight").strip().lower()
    if theme not in THEMES:
        _warn(f"未知配色主题“{theme}”，已改用 midnight（可选：{' / '.join(THEMES)}）")
        theme = "midnight"

    if args.title is not None:
        title = args.title
    else:
        title = meta.get("title", "").strip() or first_h1(body)
    if not title.strip():
        raise KitError("缺少标题：请用 --title 指定，或用 --input 指向带 title 的 Markdown 文件")

    subtitle = args.subtitle if args.subtitle is not None else meta.get("subtitle", "")
    if args.tag is not None:
        tag = args.tag
    elif meta.get("tag"):
        tag = meta["tag"]
    else:
        tag = "内容手记"

    fonts = FontBook(custom_path=args.font, on_warn=_warn)
    kinds = ["wechat", "square", "xhs"] if args.kind == "all" else [args.kind]
    results = generate_covers(
        title=title, subtitle=subtitle, tag=tag, theme=theme, outdir=args.outdir, kinds=kinds, fonts=fonts
    )
    for path, (width, height) in results:
        print(f"[OK] {path.name}  {width}x{height}  -> {_display_path(path)}")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    html_paths: List[Path] = []
    title: Optional[str] = args.title
    body: Optional[str] = None

    if args.input:
        if args.input == "-":
            raw = _read_stdin_text()
            meta, body_text, _ = split_frontmatter(raw)
            body = body_text
            if title is None:
                title = meta.get("title", "").strip() or first_h1(body_text) or None
        else:
            path = Path(args.input)
            if not path.is_file():
                raise KitError(f"找不到输入文件：{args.input}")
            if path.suffix.lower() in (".html", ".htm"):
                html_paths.append(path)
            else:
                raw = _read_text(path)
                meta, body_text, _ = split_frontmatter(raw)
                body = body_text
                if title is None:
                    title = meta.get("title", "").strip() or first_h1(body_text) or None

    if args.text is not None:
        body = args.text
    if args.html:
        html_paths.append(Path(args.html))

    if not title and body is None and not html_paths:
        raise KitError("没有可检查的内容：请提供标题、正文、Markdown 文件或 HTML 文件（--title / --text / input / --html）")

    html_issues: List[str] = []
    for hp in html_paths:
        if not hp.is_file():
            raise KitError(f"找不到 HTML 文件：{hp}")
        issues = check_html_text(_read_text(hp))
        html_issues += [f"{hp.name} {issue}" if len(html_paths) > 1 else issue for issue in issues]

    base_words = _parse_words(args.words) if args.words is not None else None
    extra_words = _parse_words(args.extra_words)
    report = check_copy(
        title=title,
        body=body or "",
        platform=args.platform,
        limit=args.limit,
        words=base_words,
        extra_words=extra_words,
        html_issues=html_issues,
        html_checked=bool(html_paths),
    )
    print(format_check_report(report))
    return 0


def _cmd_batch(args: argparse.Namespace) -> int:
    in_dir = Path(args.input_dir)
    if not in_dir.is_dir():
        raise KitError(f"找不到输入目录：{args.input_dir}")
    files = sorted(
        p for p in in_dir.iterdir() if p.is_file() and p.suffix.lower() in (".md", ".markdown", ".txt")
    )
    if not files:
        raise KitError("目录里没有可处理的 .md / .markdown / .txt 文件")
    out_root = Path(args.outdir)
    fonts = None if args.no_covers else FontBook(custom_path=args.font, on_warn=_warn)
    ok_count, failed = 0, 0
    for path in files:
        try:
            text = _read_text(path)
            meta, body, _ = split_frontmatter(text)
            title = meta.get("title", "").strip() or first_h1(body) or path.stem
            subtitle = meta.get("subtitle", "")
            tag = meta.get("tag", "").strip() or "内容手记"
            theme = (meta.get("theme", "") or args.theme or "midnight").strip().lower()
            if theme not in THEMES:
                _warn(f"{path.name} 的配色主题“{theme}”无效，已改用 midnight")
                theme = "midnight"
            post_dir = out_root / path.stem
            if not args.no_covers:
                generate_covers(
                    title=title, subtitle=subtitle, tag=tag, theme=theme, outdir=post_dir / "covers", fonts=fonts
                )
            ctx = RenderContext(embed_images=bool(args.embed_images), source_dir=path.resolve().parent, output_dir=post_dir)
            doc, _info = convert_markdown(text, ctx, fallback_title=path.stem)
            _write_text(post_dir / "article.html", doc)
            for warning in ctx.warnings:
                _warn(f"{path.name}：{warning}")
            print(f"[OK] {path.name} -> {_display_path(post_dir / 'article.html')}")
            ok_count += 1
        except KitError as exc:
            failed += 1
            _warn(f"跳过 {path.name}：{exc}")
    print(f"批量处理完成：成功 {ok_count} 篇，跳过 {failed} 篇。输出目录：{_display_path(out_root)}")
    return 0 if failed == 0 else 1


def _cmd_demo(_args: argparse.Namespace) -> int:
    examples = BASE_DIR / "examples"
    source = examples / "posts" / "sample.md"
    if not source.is_file():
        raise KitError("找不到示例文章 examples/posts/sample.md，无法运行 demo")
    text = _read_text(source)
    meta, body, _ = split_frontmatter(text)
    title = meta.get("title", "").strip() or first_h1(body) or "示例文章"
    subtitle = meta.get("subtitle", "")
    tag = meta.get("tag", "").strip() or "内容手记"
    theme = (meta.get("theme", "") or "midnight").strip().lower()
    if theme not in THEMES:
        _warn(f"示例文章的配色主题“{theme}”无效，已改用 midnight")
        theme = "midnight"

    fonts = FontBook(custom_path=None, on_warn=_warn)

    _write_text(examples / "sample_raw.md", text)
    print(f"[OK] 原始文案  -> {_display_path(examples / 'sample_raw.md', base=BASE_DIR)}")

    results = generate_covers(
        title=title, subtitle=subtitle, tag=tag, theme=theme, outdir=examples / "covers",
        kinds=["wechat", "square", "xhs"], fonts=fonts,
    )
    for path, (width, height) in results:
        print(f"[OK] {path.name}  {width}x{height}  -> {_display_path(path, base=BASE_DIR)}")

    ctx = RenderContext(embed_images=True, source_dir=source.resolve().parent, output_dir=examples)
    doc, info = convert_markdown(text, ctx, fallback_title=source.stem)
    _write_text(examples / "sample_article.html", doc)
    for warning in ctx.warnings:
        _warn(warning)
    print(
        f"[OK] 排版文章  -> {_display_path(examples / 'sample_article.html', base=BASE_DIR)}"
        f"（内嵌图片 {ctx.embedded_images} 张）"
    )

    html_issues = check_html_text(doc)
    report = check_copy(title=info["title"], body=body, platform="all", html_issues=html_issues, html_checked=True)
    print("")
    print(format_check_report(report))
    if html_issues:
        _warn("示例 HTML 存在标签闭合问题，请检查转换器")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="content_kit.py",
        description="自媒体内容生产小工具：本地排版、封面生成、发布前检查（离线、零上传）。",
        epilog="第一次使用可直接运行：python content_kit.py demo",
    )
    parser.add_argument("--version", action="version", version=f"content_kit {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_format = sub.add_parser("format", help="Markdown / 纯文本 -> 可粘贴进公众号编辑器的内联样式 HTML")
    p_format.add_argument("input", help="Markdown 或纯文本文件；- 表示从标准输入读取")
    p_format.add_argument("-o", "--output", default="output/article.html", help="输出 HTML 路径（默认 output/article.html）")
    p_format.add_argument("--embed-images", action="store_true", help="把本地图片转成 base64 内嵌进 HTML（不联网）")
    p_format.set_defaults(func=_cmd_format)

    p_cover = sub.add_parser("cover", help="生成公众号 2.35:1、1:1、小红书 3:4 封面")
    p_cover.add_argument("--title", help="封面大标题（必填，除非用 --input 从 Markdown 读取）")
    p_cover.add_argument("--subtitle", help="副标题（可省略）")
    p_cover.add_argument("--tag", help="栏目标签（省略时取 --input 的 tag 或默认“内容手记”；传空字符串可隐藏）")
    p_cover.add_argument("--theme", choices=list(THEMES), help="配色主题：midnight / ember / forest")
    p_cover.add_argument("-i", "--input", help="从 Markdown 的 frontmatter 读取 title/subtitle/tag/theme 作为默认值")
    p_cover.add_argument("--kind", choices=["all", "wechat", "square", "xhs"], default="all", help="生成哪种版式（默认 all）")
    p_cover.add_argument("--outdir", default="output/covers", help="输出目录（默认 output/covers）")
    p_cover.add_argument("--font", help="指定本机字体文件路径（默认自动查找系统中文字体）")
    p_cover.set_defaults(func=_cmd_cover)

    p_check = sub.add_parser("check", help="检查标题字数、外链、禁用词与 HTML 标签闭合（只提示，不阻断）")
    p_check.add_argument("input", nargs="?", help="Markdown / 纯文本文件；- 为标准输入；.html 文件只做标签闭合检查")
    p_check.add_argument("--title", help="标题（不给时从输入文件的 frontmatter 或一级标题读取）")
    p_check.add_argument("--text", help="直接提供正文文本（配合 --title 使用）")
    p_check.add_argument("--html", help="额外检查该 HTML 文件的标签闭合")
    p_check.add_argument("--platform", choices=["all", "wechat", "xhs"], default="all", help="按哪些平台的默认上限检查（默认 all，均为 20 字）")
    p_check.add_argument("--limit", type=int, help="手动指定标题字数上限（覆盖平台默认值）")
    p_check.add_argument("--words", help="自定义禁用词表，用逗号分隔（覆盖内置词表）")
    p_check.add_argument("--extra-words", default="", help="在内置/自定义词表上追加禁用词，用逗号分隔")
    p_check.set_defaults(func=_cmd_check)

    p_batch = sub.add_parser("batch", help="批量处理目录中的 Markdown / 纯文本：每篇生成 HTML 与三张封面")
    p_batch.add_argument("input_dir", help="存放 .md / .markdown / .txt 的目录")
    p_batch.add_argument("--outdir", default="output/batch", help="输出根目录（默认 output/batch，每篇一个子目录）")
    p_batch.add_argument("--theme", choices=list(THEMES), help="frontmatter 未指定 theme 时使用的配色（默认 midnight）")
    p_batch.add_argument("--no-covers", action="store_true", help="只生成 HTML，不生成封面")
    p_batch.add_argument("--embed-images", action="store_true", help="把本地图片转成 base64 内嵌进 HTML")
    p_batch.add_argument("--font", help="指定本机字体文件路径")
    p_batch.set_defaults(func=_cmd_batch)

    p_demo = sub.add_parser("demo", help="一键重新生成 examples/ 下的示例文案、HTML 与三张封面")
    p_demo.set_defaults(func=_cmd_demo)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    _ensure_utf8_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except KitError as exc:
        print(f"[错误] {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"[错误] 文件读写失败：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
