#!/usr/bin/env python3
"""Convert docs/external-design.md to a standalone HTML page (docs/external-design.html).

The Markdown file is the source; re-run this script after editing it:

    python3 docs/build-html.py [input.md] [output.html]

Only the Markdown subset used by the design document is supported (standard library only):
headings, paragraphs, "-" lists, pipe tables, fenced code blocks (also indented inside
list items), horizontal rules, **bold**, `code` and [links](https://...). ```mermaid blocks are rendered in the
browser by Mermaid (loaded from a CDN; without network access the diagram source is shown).
"""

import html
import re
import sys
from pathlib import Path

DOCS = Path(__file__).parent
MERMAID_URL = "https://cdn.jsdelivr.net/npm/mermaid@11.4.1/dist/mermaid.min.js"


def inline(text):
    """Escape text and convert `code`, **bold** (may contain code) and [links](url)."""
    codes = []

    def stash(m):
        codes.append("<code>" + html.escape(m.group(1)) + "</code>")
        return f"\0{len(codes) - 1}\0"

    text = html.escape(re.sub(r"`([^`]*)`", stash, text))
    text = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2">\1</a>', text)
    return re.sub(r"\0(\d+)\0", lambda m: codes[int(m.group(1))], text)


def split_row(line):
    """Split a table row on | outside of `code` spans."""
    cells, cur, in_code = [], "", False
    for ch in line.strip().strip("|"):
        if ch == "`":
            in_code = not in_code
        if ch == "|" and not in_code:
            cells.append(cur.strip())
            cur = ""
        else:
            cur += ch
    cells.append(cur.strip())
    return cells


def slug(text, used):
    base = re.sub(r"[^\w\-]+", "-", text.strip().lower()).strip("-") or "section"
    s, n = base, 2
    while s in used:
        s, n = f"{base}-{n}", n + 1
    used.add(s)
    return s


def convert(md):
    lines = md.splitlines()
    body, toc, used = [], [], set()
    title = ""
    i = 0
    para, items = [], []

    def flush():
        if para:
            body.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()
        if items:
            body.append("<ul>" + "".join(f"<li>{x}</li>" for x in items) + "</ul>")
            items.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        fence = re.match(r"^(\s*)```(\w*)\s*$", line)
        if fence:
            indent, lang = len(fence.group(1)), fence.group(2)
            i += 1
            code = []
            while i < len(lines) and not re.match(r"^\s*```\s*$", lines[i]):
                code.append(lines[i][indent:] if lines[i][:indent].strip() == "" else lines[i])
                i += 1
            i += 1
            src = html.escape("\n".join(code))
            if lang == "mermaid":
                block = f'<figure class="diagram"><pre class="mermaid">{src}</pre></figure>'
            else:
                cls = f' class="language-{lang}"' if lang else ""
                block = f"<pre><code{cls}>{src}</code></pre>"
            if indent and items:
                items[-1] += block  # code block belonging to the current list item
            else:
                flush()
                body.append(block)
            continue

        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            flush()
            level, text = len(heading.group(1)), heading.group(2).strip()
            if level == 1 and not title:
                title = text
                body.append(f"<h1>{inline(text)}</h1>")
            else:
                hid = slug(text, used)
                body.append(f'<h{level} id="{hid}">{inline(text)}</h{level}>')
                if level in (2, 3):
                    toc.append((level, hid, text))
            i += 1
            continue

        if stripped.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|[\s\-:|]+\|\s*$", lines[i + 1]):
            flush()
            head = split_row(line)
            i += 2
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(split_row(lines[i]))
                i += 1
            t = ["<div class=\"table-wrap\"><table><thead><tr>"]
            t += [f"<th>{inline(c)}</th>" for c in head]
            t.append("</tr></thead><tbody>")
            for r in rows:
                t.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>")
            t.append("</tbody></table></div>")
            body.append("".join(t))
            continue

        if re.match(r"^-{3,}\s*$", stripped):
            flush()
            body.append("<hr>")
        elif stripped.startswith("- "):
            if para:
                flush()
            items.append(inline(stripped[2:]))
        elif not stripped:
            if para:
                flush()
        elif items and line.startswith("  "):
            items[-1] += " " + inline(stripped)  # continuation of a list item
        else:
            if items:
                flush()
            para.append(stripped)
        i += 1
    flush()
    return title, body, toc


def render(title, body, toc):
    nav = []
    for level, hid, text in toc:
        nav.append(f'<li class="l{level}"><a href="#{hid}">{inline(text)}</a></li>')
    return TEMPLATE.format(
        title=html.escape(title),
        toc="\n".join(nav),
        body="\n".join(body),
        mermaid_url=MERMAID_URL,
    )


TEMPLATE = """<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<!-- Generated from external-design.md by build-html.py. Do not edit by hand. -->
<style>
  :root {{
    --bg: #f6f7f9; --surface: #ffffff; --text: #1f2328; --muted: #59636e;
    --border: #d8dee4; --accent: #2f5bd3; --code-bg: #eff1f3; --th-bg: #f0f3f6;
  }}
  @media (prefers-color-scheme: dark) {{
    :root {{
      --bg: #0f1216; --surface: #171b21; --text: #e6e8eb; --muted: #9aa4ae;
      --border: #2f3640; --accent: #7aa2ff; --code-bg: #222831; --th-bg: #1f252d;
    }}
  }}
  * {{ box-sizing: border-box; }}
  html {{ scroll-padding-top: 16px; }}
  body {{ margin: 0; background: var(--bg); color: var(--text);
    font: 15px/1.75 system-ui, -apple-system, "Segoe UI", "Hiragino Sans", "Noto Sans JP", Meiryo, sans-serif; }}
  .layout {{ display: grid; grid-template-columns: 280px minmax(0, 1fr); max-width: 1400px; margin: 0 auto; }}
  nav {{ position: sticky; top: 0; height: 100vh; overflow-y: auto; padding: 24px 12px 24px 20px;
    border-right: 1px solid var(--border); font-size: 13px; }}
  nav .nav-title {{ font-weight: 700; color: var(--muted); margin: 0 0 8px; font-size: 12px; letter-spacing: .05em; }}
  nav ul {{ list-style: none; margin: 0; padding: 0; }}
  nav li.l3 {{ padding-left: 14px; }}
  article a {{ color: var(--accent); overflow-wrap: anywhere; }}
  nav a {{ display: block; padding: 3px 8px; border-radius: 4px; color: var(--muted); text-decoration: none; line-height: 1.5; }}
  nav a:hover {{ background: var(--code-bg); color: var(--text); }}
  nav a.active {{ color: var(--accent); background: var(--code-bg); }}
  main {{ padding: 32px 48px 80px; min-width: 0; }}
  article {{ background: var(--surface); border: 1px solid var(--border); border-radius: 8px; padding: 32px 40px; }}
  h1 {{ font-size: 26px; line-height: 1.4; margin: 0 0 20px; }}
  h2 {{ font-size: 21px; margin: 44px 0 12px; padding-bottom: 6px; border-bottom: 2px solid var(--border); }}
  h3 {{ font-size: 17px; margin: 32px 0 8px; }}
  h4 {{ font-size: 15px; margin: 24px 0 6px; color: var(--muted); }}
  p, ul {{ margin: 8px 0; }}
  hr {{ border: 0; border-top: 1px solid var(--border); margin: 32px 0; }}
  code {{ font: 0.88em/1.5 ui-monospace, SFMono-Regular, Consolas, monospace; background: var(--code-bg);
    padding: 1px 5px; border-radius: 4px; overflow-wrap: anywhere; }}
  pre {{ background: var(--code-bg); padding: 12px 16px; border-radius: 6px; overflow-x: auto; line-height: 1.5; }}
  pre code {{ background: none; padding: 0; overflow-wrap: normal; }}
  .table-wrap {{ overflow-x: auto; margin: 12px 0; }}
  table {{ border-collapse: collapse; width: 100%; font-size: 14px; }}
  th, td {{ border: 1px solid var(--border); padding: 6px 10px; text-align: left; vertical-align: top; }}
  th {{ background: var(--th-bg); white-space: nowrap; }}
  td:first-child {{ white-space: nowrap; }}
  figure.diagram {{ margin: 16px 0; overflow-x: auto; }}
  pre.mermaid {{ background: var(--surface); border: 1px solid var(--border); text-align: center; }}
  pre.mermaid:not([data-processed]) {{ text-align: left; }}
  @media (max-width: 900px) {{
    .layout {{ display: block; }}
    nav {{ position: static; height: auto; border-right: 0; border-bottom: 1px solid var(--border); padding: 16px; }}
    main {{ padding: 16px; }}
    article {{ padding: 20px 16px; }}
    td:first-child {{ white-space: normal; }}
  }}
  @media print {{
    nav {{ display: none; }}
    .layout {{ display: block; }}
    main {{ padding: 0; }}
    article {{ border: 0; padding: 0; }}
    h2, h3, h4 {{ break-after: avoid; }}
    tr, figure, pre {{ break-inside: avoid; }}
  }}
</style>
</head>
<body>
<div class="layout">
<nav aria-label="目次">
<p class="nav-title">目次</p>
<ul>
{toc}
</ul>
</nav>
<main>
<article>
{body}
</article>
</main>
</div>
<script src="{mermaid_url}"></script>
<script>
  if (window.mermaid) {{
    const dark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    mermaid.initialize({{ startOnLoad: true, theme: dark ? "dark" : "default", securityLevel: "strict" }});
  }}
  // Highlight the current section in the table of contents.
  const links = new Map([...document.querySelectorAll("nav a")].map(a => [a.hash.slice(1), a]));
  const observer = new IntersectionObserver(entries => {{
    for (const e of entries) {{
      if (!e.isIntersecting) continue;
      links.forEach(a => a.classList.remove("active"));
      links.get(e.target.id)?.classList.add("active");
    }}
  }}, {{ rootMargin: "0px 0px -75% 0px" }});
  document.querySelectorAll("h2[id], h3[id]").forEach(h => observer.observe(h));
</script>
</body>
</html>
"""


def main():
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else DOCS / "external-design.md"
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else src.with_suffix(".html")
    title, body, toc = convert(src.read_text(encoding="utf-8"))
    dst.write_text(render(title, body, toc), encoding="utf-8")
    print(f"wrote {dst}")


if __name__ == "__main__":
    main()
