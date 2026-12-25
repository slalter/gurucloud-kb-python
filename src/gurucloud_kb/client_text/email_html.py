"""Markdown -> email-safe HTML: real lists, bold and links that survive Gmail, Outlook and Apple Mail.

The plain-text part of an email keeps the source; this builds the HTML part
from the same text, so both parts say the same thing.

The source is HTML-escaped BEFORE markdown runs, so literal tags in the text
stay inert and visible, and link destinations are scheme-checked. Tables and
code get inline styles, because email clients drop stylesheets.

Needs ``markdown`` and ``markupsafe`` (the ``client-text`` extra). A signature
is the sender's to append; never bake one in.
"""
from __future__ import annotations

import re
from html import unescape

from markupsafe import escape

from .layout import item_kind, plain_layout

# Schemes an agent-authored link may point at. Anything else with an explicit
# scheme (javascript:, data:, vbscript:, ...) gets its href neutralized;
# scheme-less relative URLs and fragments pass through.
_SAFE_SCHEME = re.compile(r"^(?:https?|mailto|tel):", re.IGNORECASE)
_HAS_SCHEME = re.compile(r"^[a-z][a-z0-9+.\-]*:", re.IGNORECASE)
_HREF_ATTR = re.compile(r'href="([^"]*)"')


def neutralize_unsafe_hrefs(html: str) -> str:
    """Rewrite href attributes whose scheme is not on the allowlist.

    Entity-decodes and strips whitespace/control characters first so encoded
    or split schemes (``java\\tscript:``) can't sneak past the check.
    """

    def repl(match: re.Match[str]) -> str:
        href = match.group(1)
        cleaned = re.sub(r"[\s\x00-\x1f]+", "", unescape(href))
        if _SAFE_SCHEME.match(cleaned) or not _HAS_SCHEME.match(cleaned):
            return match.group(0)
        return 'href="#"'

    return _HREF_ATTR.sub(repl, html)


# Inline styles injected into markdown-generated tables so they render with
# visible structure in clients that strip <style> blocks (i.e. all of them).
_TABLE_STYLE = "border-collapse: collapse; margin: 8px 0;"
_CELL_STYLE = "border: 1px solid #d0d7de; padding: 4px 10px; text-align: left;"


def _style_tables(html: str) -> str:
    """Add inline border/padding styles to bare markdown-generated tables."""
    html = re.sub(r"<table>", f'<table style="{_TABLE_STYLE}">', html)
    html = re.sub(r"<(th|td)>", rf'<\1 style="{_CELL_STYLE}">', html)
    return html


_CODE_ELEMENT = re.compile(r"(<code[^>]*>)(.*?)(</code>)", re.DOTALL)
_PRE_STYLE = (
    "background: #f6f8fa; padding: 8px 10px; border-radius: 4px; "
    "white-space: pre; overflow-x: auto; font-size: 12px; line-height: 1.4;"
)


def _undo_code_double_escape(html: str) -> str:
    """Remove the second escape markdown adds inside code.

    The source is escaped before markdown runs, and markdown escapes code
    content again, so a ``"`` in a code span came out as a literal ``&#34;``
    on screen (kanban 88755add). One ``&amp;`` -> ``&``
    pass inside ``<code>`` reverses exactly markdown's extra level; the
    escape-first level stays, so code text still renders as inert text.
    """
    return _CODE_ELEMENT.sub(
        lambda m: m.group(1) + m.group(2).replace("&amp;", "&") + m.group(3), html
    )


def _style_code_blocks(html: str) -> str:
    """Inline styles for fenced blocks (email clients drop <style> blocks)."""
    return html.replace("<pre>", f'<pre style="{_PRE_STYLE}">')


def render_email_html(text: str | None) -> str:
    """Render agent markdown to an email-safe HTML body string.

    Escape-then-render: raw HTML in the source shows as literal text; unsafe
    link schemes (javascript:, data:, ...) are neutralized. Falls back to
    escaped ``<p>`` paragraphs if the markdown package is unavailable.
    """
    safe_source = str(escape(text or ""))
    # Escape-first turns line-leading '>' into '&gt;', which would silently
    # disable blockquote syntax. Restore ONLY line-leading quote markers
    # (including nested '&gt; &gt;'); a mid-line '&gt;' stays escaped.
    safe_source = re.sub(
        r"(?m)^((?:\s*&gt;)+)",
        lambda m: m.group(1).replace("&gt;", ">"),
        safe_source,
    )
    try:
        from markdown import markdown as render_md

        html = render_md(
            safe_source, extensions=["sane_lists", "nl2br", "tables", "fenced_code"]
        )
        html = _style_code_blocks(_undo_code_double_escape(html))
        return _style_tables(neutralize_unsafe_hrefs(html))
    except Exception:  # noqa: BLE001 — never fail a send over markdown rendering
        paras = [p for p in safe_source.split("\n\n") if p.strip()]
        return "".join(
            "<p>{}</p>".format(p.replace("\n", "<br>")) for p in paras
        )


def note_html(text: str | None) -> str:
    """The HTML part of a note: ``plain_layout(text)`` rendered with real lists.

    Send ``plain_layout(text)`` as the plain-text part beside it. Markdown needs
    a blank line where a list starts, ends or changes kind; it is added here, for the HTML only.
    """
    lines: list[str] = []
    for line in plain_layout(text).splitlines():
        if lines and lines[-1] and line and item_kind(line) != item_kind(lines[-1]):
            lines.append("")
        lines.append(line)
    return render_email_html("\n".join(lines))
