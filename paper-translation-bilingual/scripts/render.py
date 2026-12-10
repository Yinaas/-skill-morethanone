#!/usr/bin/env python3
"""render.py -- Step 6: structure-isomorphic rendering, three views from one dataset.

View A  bilingual.md          block view (default, human + diff)
View B  bilingual.layout.txt  monospace layout mirror (only when width_selftest
                              passes; otherwise skipped with a note)
View C  bilingual.html        self-contained side-by-side with anchors

Width algorithm (mandatory for view B):
  unicodedata.east_asian_width(c) in (W,F) -> 2 else 1. Line width = max source
  line display width * 1.1, min 100. Right margin keeps 7 cols for L-numbers.
  align=center -> left pad (avail - text_width)//2. indent_chars=N -> N*2 cols.
  One source line = one output line (no reflow). Tables: box-drawing chars,
  column width = max cell display width + 2.

Usage:
  python3 render.py --structure structure.json --glossary glossary.json \
      --trans trans.jsonl --out-dir /app/output [--no-html] [--no-layout]
"""
import argparse
import json
import os
import re
import unicodedata

KIND_ZH = {"title": "标题", "author": "作者", "affiliation": "单位",
           "heading": "章节标题", "abstract": "摘要", "body": "正文",
           "figure_caption": "图题注", "table_caption": "表题注",
           "table_header": "表头", "equation": "公式", "reference": "参考文献",
           "footnote": "脚注"}


def dw(s):
    return sum(2 if unicodedata.east_asian_width(c) in ("W", "F") else 1 for c in s)


def pad_to(s, width):
    return s + " " * max(0, width - dw(s))


def center_line(s, width):
    left = max(0, (width - dw(s)) // 2)
    return " " * left + s


def width_selftest():
    probe = "中a，b文 12"
    if dw(probe) != 2 + 1 + 2 + 1 + 2 + 1 + 2:
        return False, f"dw({probe!r})={dw(probe)}"
    c = center_line("图 2 响应曲线", 40)
    left = len(c) - len(c.lstrip())
    right = 40 - dw(c)
    if abs(left - right) > 1:
        return False, f"center pad {left} vs {right}"
    return True, "ok"


def anchor(seg):
    return f"p{seg['page']}·{seg['seg_id']}·{seg.get('section') or '?'}"


def render_a(st, gl, trans):
    out = ["# 双语对照稿（视图 A：块式对照）\n"]
    terms = gl.get("entries", [])
    out.append(f"源文件：{st.get('source_pdf')}　段数：{len(st['paragraphs'])}　"
               f"术语：{len(terms)} 条（locked={gl.get('locked')}）\n")
    for seg in st["paragraphs"]:
        bt = seg["block_type"]
        tr = trans.get(seg["seg_id"], {})
        zh = tr.get("translation_zh", "【未译】")
        mark = f"（{KIND_ZH.get(bt, bt)}）"
        out.append(f"\n**─── {seg['seg_id']} · p.{seg['page']} · "
                   f"{seg.get('section') or '文前'} · {bt}{mark} ───**\n")
        if bt == "heading":
            out.append(f"EN  {'#' * (seg.get('level') or 1)} {seg['text']}")
            out.append(f"ZH  {'#' * (seg.get('level') or 1)} {zh}\n")
        else:
            out.append(f"EN  {seg['text']}\n")
            out.append(f"ZH  {zh}\n")
        if tr.get("rationale"):
            out.append(f"译法依据  {tr['rationale']}")
        if tr.get("uncertainty"):
            out.append(f"不确定  {tr['uncertainty']}")
        out.append("")
    out.append("\n## 附录：术语台账\n")
    out.append("| 术语 | 缩写 | 锁定译名 | 依据 | 置信度 | 首现 |")
    out.append("|---|---|---|---|---|---|")
    for e in terms:
        cand = e["candidates"][0]["basis"] if e.get("candidates") else ""
        out.append(f"| {e['source']} | {','.join(e.get('alias', [])) or '—'} | "
                   f"{e.get('locked_zh') or '（留空，待人工）'} | {cand} | "
                   f"{e.get('confidence', '')} | {e.get('first_at', '')} |")
    return "\n".join(out) + "\n"


def render_b(st, trans):
    ok, msg = width_selftest()
    if not ok:
        return None, f"等宽视图未启用：宽度自测未通过（{msg}）"
    width = 100
    out = []
    cur_page, ln_no = None, 0
    for seg in st["paragraphs"]:
        if seg["page"] != cur_page:
            cur_page = seg["page"]
            out.append("─" * (width - 12) + f" p.{cur_page} ─────")
        zh = trans.get(seg["seg_id"], {}).get("translation_zh", "【未译】")
        bt = seg["block_type"]
        lines = zh.split("\n") if zh else [""]
        body = []
        if bt == "heading":
            body = [f"{'  ' * ((seg.get('level') or 1) - 1)}{zh}"]
        elif bt == "figure_caption" or seg.get("align") == "center":
            body = [center_line(l, width - 7) for l in lines]
        else:
            ind = "　" * min(seg.get("indent_chars", 0), 2)  # 正文缩进通常=2
            body = [ind + lines[0]] + lines[1:]
        for l in body:
            ln_no += 1
            out.append(pad_to(l, width - 7) + f"L{ln_no} {seg['seg_id']}")
    return "\n".join(out) + "\n", "ok"


def render_c(st, gl, trans, pages_dir="pages"):
    rows = []
    for seg in st["paragraphs"]:
        bt = seg["block_type"]
        tr = trans.get(seg["seg_id"], {})
        zh = tr.get("translation_zh", "【未译】")
        unc = tr.get("uncertainty", "")
        lvl = seg.get("level") or 1
        page_img = f"{pages_dir}/p{seg['page']}.png"
        link = f'<a href="{page_img}#xywh={seg["bbox"][0]},{seg["bbox"][1]},{seg["bbox"][2]-seg["bbox"][0]},{seg["bbox"][3]-seg["bbox"][1]}">{anchor(seg)}</a>'
        cls = f"h{lvl}" if bt == "heading" else bt
        rows.append(f'<div class="row {cls}" id="{seg["seg_id"]}">'
                    f'<div class="meta">{link}<br>{bt}</div>'
                    f'<div class="en">{esc(seg["text"])}</div>'
                    f'<div class="zh">{esc(zh)}{("<sup class=unc>〔!〕</sup>" if unc else "")}</div></div>')
    html = f"""<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>双语对照（视图 C）</title><style>
body{{font-family:sans-serif;margin:1em;background:#fafafa}}
.row{{display:grid;grid-template-columns:9em 1fr 1fr;gap:.6em;padding:.5em;
border-bottom:1px solid #ddd;align-items:start}}
.meta{{font-size:.8em;color:#666}}
.en{{color:#333}} .zh{{color:#000}}
.h1 .zh,.h1 .en{{font-size:1.3em;font-weight:700}}
.h2 .zh,.h2 .en{{font-size:1.15em;font-weight:600}}
.figure_caption .zh,.figure_caption .en,.table_caption .zh,.table_caption .en{{text-align:center;font-style:italic}}
.unc{{color:#c00}} .equation .en,.equation .zh{{font-family:serif;text-align:center}}
</style></head><body><h1>双语对照（视图 C，自包含）</h1>
{''.join(rows)}
</body></html>"""
    return html


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--structure", required=True)
    ap.add_argument("--glossary", required=True)
    ap.add_argument("--trans", required=True)
    ap.add_argument("--out-dir", required=True)
    a = ap.parse_args()

    st = json.load(open(a.structure))
    gl = json.load(open(a.glossary)) if a.glossary and os.path.exists(a.glossary) \
        else {"entries": [], "locked": False}
    trans = {}
    for ln in open(a.trans):
        r = json.loads(ln)
        trans[r["seg_id"]] = r
    os.makedirs(a.out_dir, exist_ok=True)
    with open(os.path.join(a.out_dir, "bilingual.md"), "w") as f:
        f.write(render_a(st, gl, trans))
    btxt, bmsg = render_b(st, trans)
    if btxt:
        with open(os.path.join(a.out_dir, "bilingual.layout.txt"), "w") as f:
            f.write(btxt)
    else:
        with open(os.path.join(a.out_dir, "bilingual.layout.SKIPPED.txt"), "w") as f:
            f.write(bmsg + "\n")
    with open(os.path.join(a.out_dir, "bilingual.html"), "w") as f:
        f.write(render_c(st, gl, trans))
    print(json.dumps({"views": ["bilingual.md", "bilingual.html"] +
                      (["bilingual.layout.txt"] if btxt else []),
                      "layout_view": bmsg}, ensure_ascii=False))


if __name__ == "__main__":
    main()
