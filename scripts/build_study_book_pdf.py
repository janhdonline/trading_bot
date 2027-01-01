from __future__ import annotations

import base64
import html
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MD_PATH = ROOT / "docs" / "ApexQuantLab_Complete_Study_Book_BN.md"
HTML_PATH = ROOT / "docs" / ".study_book_render.html"
PDF_PATH = ROOT / "docs" / "ApexQuantLab_Complete_Study_Book_BN.pdf"


def _inline(text: str) -> str:
    # Escape HTML first, then apply inline markdown (code, bold, italic)
    s = html.escape(text)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", s)
    return s


def _embed_img(rel_path: str) -> str:
    p = (MD_PATH.parent / rel_path).resolve()
    if not p.exists():
        return ""
    b64 = base64.b64encode(p.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def md_to_book_html(md_text: str) -> str:
    lines = md_text.splitlines()
    body_parts: list[str] = []
    i = 0
    n = len(lines)

    # Skip top title & metadata block (we render a dedicated Cover Page)
    while i < n and not lines[i].startswith("## সূচিপত্র"):
        i += 1

    in_ul = False
    in_ol = False

    def close_lists() -> None:
        nonlocal in_ul, in_ol
        if in_ul:
            body_parts.append("</ul>")
            in_ul = False
        if in_ol:
            body_parts.append("</ol>")
            in_ol = False

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            close_lists()
            i += 1
            continue

        if stripped == "---":
            close_lists()
            i += 1
            continue

        # Code block
        if stripped.startswith("```"):
            close_lists()
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(html.escape(lines[i]))
                i += 1
            code_blob = chr(10).join(code_lines)
            body_parts.append(f"<pre class='arch-pre'><code>{code_blob}</code></pre>")
            i += 1
            continue

        # Image + optional caption on next line
        img_m = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if img_m:
            close_lists()
            alt_txt, src_rel = img_m.group(1), img_m.group(2)
            caption = alt_txt
            nxt = lines[i + 1].strip() if i + 1 < n else ""
            if nxt.startswith("*") and nxt.endswith("*"):
                caption = nxt.strip("*")
                i += 1
            data_uri = _embed_img(src_rel)
            cls = "fig-mobile" if "iphone" in src_rel.lower() else "fig-desktop"
            body_parts.append(
                f"<figure class='shot {cls}'>"
                f"<img src='{data_uri}' alt='{html.escape(alt_txt)}' />"
                f"<figcaption>{_inline(caption)}</figcaption>"
                f"</figure>"
            )
            i += 1
            continue

        # Headings
        if stripped.startswith("## "):
            close_lists()
            title = stripped[3:].strip()
            is_toc = "সূচিপত্র" in title
            cls = "toc-h2" if is_toc else "chapter-h2"
            body_parts.append(f"<h2 class='{cls}'>{_inline(title)}</h2>")
            i += 1
            continue

        if stripped.startswith("### "):
            close_lists()
            body_parts.append(f"<h3>{_inline(stripped[4:].strip())}</h3>")
            i += 1
            continue

        # Blockquote / Callout
        if stripped.startswith("> "):
            close_lists()
            q_lines: list[str] = []
            while i < n and lines[i].strip().startswith("> "):
                q_lines.append(_inline(lines[i].strip()[2:]))
                i += 1
            body_parts.append(f"<div class='callout'>{'<br/>'.join(q_lines)}</div>")
            continue

        # Markdown Table
        sep_line = lines[i + 1].strip() if i + 1 < n else ""
        if stripped.startswith("|") and sep_line.startswith("|") and "---" in sep_line:
            close_lists()
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            i += 2
            rows: list[list[str]] = []
            while i < n and lines[i].strip().startswith("|"):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            ths = "".join(f"<th>{_inline(h)}</th>" for h in headers)
            trs = []
            for r in rows:
                tds = "".join(f"<td>{_inline(c)}</td>" for c in r)
                trs.append(f"<tr>{tds}</tr>")
            body_parts.append(
                f"<table><thead><tr>{ths}</tr></thead><tbody>{''.join(trs)}</tbody></table>"
            )
            continue

        # Unordered list
        if stripped.startswith("- "):
            if in_ol:
                body_parts.append("</ol>")
                in_ol = False
            if not in_ul:
                body_parts.append("<ul>")
                in_ul = True
            body_parts.append(f"<li>{_inline(stripped[2:].strip())}</li>")
            i += 1
            continue

        # Ordered list
        ol_m = re.match(r"^(\d+)\.\s+(.*)$", stripped)
        if ol_m:
            if in_ul:
                body_parts.append("</ul>")
                in_ul = False
            if not in_ol:
                body_parts.append("<ol>")
                in_ol = True
            body_parts.append(f"<li>{_inline(ol_m.group(2).strip())}</li>")
            i += 1
            continue

        # Regular paragraph
        close_lists()
        body_parts.append(f"<p>{_inline(stripped)}</p>")
        i += 1

    close_lists()

    return f"""<!DOCTYPE html>
<html lang="bn">
<head>
<meta charset="UTF-8" />
<title>ApexQuantLab v9.2.0 Final — সম্পূর্ণ বাংলা স্টাডি বুক</title>
<style>
  @page {{
    size: A4;
    margin: 18mm 16mm 18mm 16mm;
    @bottom-right {{
      content: "পৃষ্ঠা " counter(page) " / " counter(pages);
      font-family: 'Noto Sans Bengali', 'Noto Sans', sans-serif;
      font-size: 8.5pt;
      color: #64748b;
    }}
    @bottom-left {{
      content: "ApexQuantLab v9.2.0 Final — বাংলা স্টাডি বুক";
      font-family: 'Noto Sans Bengali', 'Noto Sans', sans-serif;
      font-size: 8.5pt;
      color: #64748b;
    }}
  }}
  @page :first {{
    margin: 0;
    @bottom-right {{ content: none; }}
    @bottom-left {{ content: none; }}
  }}
  * {{ box-sizing: border-box; }}
  body {{
    font-family: 'Noto Sans Bengali', 'Noto Sans', sans-serif;
    font-size: 10.2pt;
    line-height: 1.65;
    color: #0f172a;
    margin: 0;
    padding: 0;
    background: #ffffff;
  }}
  .cover {{
    width: 210mm;
    height: 297mm;
    background: linear-gradient(155deg, #0b1220 0%, #111c33 55%, #0f2a2e 100%);
    color: #f8fafc;
    padding: 28mm 22mm;
    display: flex;
    flex-direction: column;
    justify-content: space-between;
    page-break-after: always;
  }}
  .cover-badge {{
    display: inline-block;
    background: rgba(16, 185, 129, 0.18);
    border: 1px solid #10b981;
    color: #34d399;
    padding: 6px 14px;
    border-radius: 999px;
    font-size: 10pt;
    font-weight: 700;
    letter-spacing: 0.4px;
  }}
  .cover h1 {{
    font-size: 28pt;
    line-height: 1.28;
    margin: 18px 0 12px 0;
    color: #ffffff;
  }}
  .cover-sub {{
    font-size: 12.5pt;
    line-height: 1.6;
    color: #cbd5e1;
    max-width: 92%;
  }}
  .cover-grid {{
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
    margin-top: 22px;
  }}
  .cover-card {{
    background: rgba(255, 255, 255, 0.06);
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 10px;
    padding: 12px 14px;
    font-size: 9.5pt;
    color: #e2e8f0;
  }}
  .cover-card strong {{
    display: block;
    color: #38bdf8;
    margin-bottom: 3px;
    font-size: 10pt;
  }}
  .cover-footer {{
    border-top: 1px solid rgba(148, 163, 184, 0.25);
    padding-top: 14px;
    font-size: 9.5pt;
    color: #94a3b8;
    display: flex;
    justify-content: space-between;
  }}
  h2.toc-h2 {{
    font-size: 17pt;
    color: #0f172a;
    border-bottom: 2.5px solid #0284c7;
    padding-bottom: 6px;
    margin-top: 0;
  }}
  h2.chapter-h2 {{
    page-break-before: always;
    font-size: 16pt;
    color: #0b1220;
    background: #f1f5f9;
    border-left: 5px solid #10b981;
    padding: 10px 14px;
    border-radius: 0 8px 8px 0;
    margin: 0 0 14px 0;
  }}
  h3 {{
    font-size: 12pt;
    color: #0369a1;
    margin: 16px 0 8px 0;
    page-break-after: avoid;
  }}
  p {{
    margin: 0 0 9px 0;
    text-align: left;
  }}
  ul, ol {{
    margin: 0 0 10px 0;
    padding-left: 20px;
  }}
  li {{
    margin-bottom: 5px;
  }}
  code {{
    font-family: 'DejaVu Sans Mono', monospace;
    font-size: 8.8pt;
    background: #f1f5f9;
    color: #0f172a;
    padding: 1px 4px;
    border-radius: 4px;
  }}
  pre.arch-pre {{
    background: #0f172a;
    color: #e2e8f0;
    padding: 12px 14px;
    border-radius: 8px;
    font-size: 7.6pt;
    line-height: 1.45;
    overflow-x: hidden;
    white-space: pre-wrap;
    page-break-inside: avoid;
  }}
  pre.arch-pre code {{
    background: transparent;
    color: #e2e8f0;
    padding: 0;
    font-size: 7.6pt;
  }}
  .callout {{
    background: #ecfdf5;
    border-left: 4px solid #10b981;
    border-radius: 0 8px 8px 0;
    padding: 10px 14px;
    margin: 12px 0;
    font-size: 9.6pt;
    color: #064e3b;
    page-break-inside: avoid;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    margin: 10px 0 14px 0;
    font-size: 8.9pt;
    line-height: 1.45;
  }}
  thead {{
    display: table-header-group;
  }}
  tr {{
    page-break-inside: avoid;
  }}
  th {{
    background: #0f172a;
    color: #ffffff;
    text-align: left;
    padding: 7px 8px;
    font-weight: 700;
    border: 1px solid #334155;
  }}
  td {{
    padding: 6px 8px;
    border: 1px solid #cbd5e1;
    vertical-align: top;
    word-break: normal;
    overflow-wrap: break-word;
  }}
  th:first-child, td:first-child {{
    min-width: 88px;
  }}
  tbody tr:nth-child(even) {{
    background: #f8fafc;
  }}
  figure.shot {{
    margin: 12px 0 14px 0;
    padding: 8px;
    background: #f8fafc;
    border: 1px solid #cbd5e1;
    border-radius: 8px;
    text-align: center;
    page-break-inside: avoid;
  }}
  figure.fig-desktop img {{
    width: 100%;
    max-height: 365px;
    object-fit: contain;
    border-radius: 4px;
  }}
  figure.fig-mobile img {{
    max-width: 245px;
    max-height: 410px;
    object-fit: contain;
    border-radius: 10px;
    border: 1px solid #94a3b8;
  }}
  figcaption {{
    font-size: 8.6pt;
    color: #475569;
    margin-top: 6px;
  }}
</style>
</head>
<body>
  <section class="cover">
    <div>
      <span class="cover-badge">APEXQUANTLAB v9.2.0 FINAL · COMPLETE STUDY BOOK</span>
      <h1>ক্রিপ্টো স্পট ট্রেডিং ও<br/>ApexQuantLab v9.2.0 Final<br/>সম্পূর্ণ বাংলা স্টাডি বুক</h1>
      <p class="cover-sub">
        একদম বিগিনার থেকে প্রো লেভেল পর্যন্ত: স্পট ট্রেডিংয়ের আসল অঙ্ক, $50 মাইক্রো-অ্যাকাউন্ট
        ম্যানেজমেন্ট, ৫-এজেন্ট অটোনমাস ডেস্ক, Binance রিয়েল এক্সিকিউশন সেফটি,
        লাইভ ড্যাশবোর্ড স্ক্রিনশট গাইড এবং ১৪ দিনের স্টাডি রোডম্যাপ।
      </p>
      <div class="cover-grid">
        <div class="cover-card">
          <strong>৮টি সম্পূর্ণ অধ্যায় + ৫৮-টার্ম শব্দকোষ</strong>
          কোডবেস থেকে সরাসরি যাচাইকৃত প্রতিটি ফর্মুলা, থ্রেশহোল্ড ও সেফটি লজিক।
        </div>
        <div class="cover-card">
          <strong>$50 মাইক্রো-অ্যাকাউন্ট বাস্তব অঙ্ক</strong>
          0.20% Binance ফি, স্লিপেজ, Fee-Dust OCO এবং Auto Single-OCO বিশ্লেষণ।
        </div>
        <div class="cover-card">
          <strong>৬টি লাইভ ড্যাশবোর্ড স্ক্রিনশট</strong>
          Simple Mode, Preview Modal, Pro Mode, Study Lab, Settings ও iPhone ভিউ।
        </div>
        <div class="cover-card">
          <strong>সৎ ও স্বচ্ছ পারফরম্যান্স অডিট</strong>
          Live ScannerBot বনাম 90D Backtest-এর আসল পার্থক্য ও Core 4 রেজাল্ট।
        </div>
      </div>
    </div>
    <div class="cover-footer">
      <span>Live Sandbox: https://apex-quant-lab.cloud.run (EXECUTION_MODE=PAPER)</span>
      <span>সংস্করণ: v9.2.0 Final · ডিসেম্বর ২০২৬</span>
    </div>
  </section>

  <main class="book-content">
    {''.join(body_parts)}
  </main>
</body>
</html>
"""


def main() -> None:
    md_text = MD_PATH.read_text(encoding="utf-8")
    html_out = md_to_book_html(md_text)
    HTML_PATH.write_text(html_out, encoding="utf-8")

    cmd = [
        "/usr/bin/google-chrome",
        "--headless=new",
        "--disable-gpu",
        "--no-sandbox",
        "--no-pdf-header-footer",
        "--allow-file-access-from-files",
        f"--print-to-pdf={PDF_PATH}",
        f"file://{HTML_PATH}",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    if res.stderr:
        print(res.stderr[:400])
    HTML_PATH.unlink(missing_ok=True)
    print(f"PDF generated: {PDF_PATH} ({PDF_PATH.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
