"""从学习资料和分义褒贬标注重建《重拾中文》v3，原资料只读。"""

import argparse
from xml.etree import ElementTree as etree
from pathlib import Path
import json, re, sqlite3, hashlib, html, collections as C, zipfile, time, itertools, sys
import genanki

if not __debug__:
    raise RuntimeError("需要启用校验，请勿使用 python -O")
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("source", type=Path, help="解压后的资料目录")
parser.add_argument("output", type=Path, help="新建的 .apkg 输出路径")
args = parser.parse_args()
S = args.source.resolve()
DB = S / "01_学习资料.db"
out = args.output.resolve()
if out.exists() or out.suffix != ".apkg":
    parser.error("请指定未使用的 .apkg 文件名")
css = Path(__file__).with_name("card.css").read_text(encoding="utf8")
cn = sqlite3.connect(DB.as_uri() + "?mode=ro&immutable=1", uri=True)
query = cn.execute
plan = {
    "汉字": (8105, 8, 1000),
    "词语": (52706, 10, 5300),
    "成语": (30160, 10, 3000),
    "谚语": (462, 1, 462),
    "歇后语": (13355, 9, 1500),
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def js(x):
    return json.dumps(x, ensure_ascii=False, separators=(",", ":"))


def h(x):
    return html.escape(str(x), quote=False)


def section(title, content):
    return "<section><h3>" + h(title) + "</h3>" + content + "</section>" if content else ""


def para(x):
    return "<p>" + h(x) + "</p>" if x else ""


back = '<div id="answer" class="z">{{答案}}</div>'


def model(k, i):
    return genanki.Model(
        1856230100 + i,
        "重拾中文 · " + k,
        fields=[dict(name=f) for f in ["条目", "正题", "反题", "答案", "编号"]],
        templates=[
            dict(
                name=name,
                qfmt="{{#" + field + '}}<div class="z">{{' + field + "}}</div>{{/" + field + "}}",
                afmt=back,
            )
            for field, name in [
                ("正题", "认读与理解" if k != "歇后语" else "接后句"),
                ("反题", "回忆与书写" if k != "歇后语" else "回忆前句"),
            ]
        ],
        css=css,
    )


media = {}
credits = {}
stats = C.Counter()
sw = C.defaultdict(list)
glyph = C.defaultdict(list)
meta = {}
notes = C.defaultdict(list)
strokes = C.defaultdict(list)
gf = {}
issues = []

labels = {}


def badge(t, i, location, han=False):
    v = labels.get((int(t), i, location))
    if not v:
        return ""
    prefix = ("组词·" if location == "组词" else "字义·") if han else ""
    kind, bg, ink = {"褒义": ("good", "#dcf4e6", "#155a39"), "贬义": ("bad", "#ffe5e2", "#882820")}[
        v
    ]
    return f'<span class="cs-eval cs-{kind}" style="display:inline-block;font:500 .78em/1.55 sans-serif;border-radius:.35em;padding:0 .38em;margin:0 .34em 0 .12em;vertical-align:.09em;white-space:nowrap;background:{bg};color:{ink}">{prefix}{v}</span>'


def prepare():
    global meta, gf

    aux = sqlite3.connect((S / "08_褒贬标注.db").as_uri() + "?mode=ro&immutable=1", uri=True)
    labels.update(
        {(t, i, p): v for t, i, p, v in aux.execute("select 目标,义序,位置,褒贬 from 褒贬标注")}
    )
    aux.close()
    meta = {w: (n, r, b, src) for w, lv, n, r, b, src, *_ in query("select * from 汉字资料")}
    mapping = dict(zip("獸屍幷瀕貍藹郵耡驕鏤顥蕆", "兽尸并濒狸蔼邮锄骄镂颢蒇"))
    for t, w, o, y, m, *_ in query("select * from 说文字头 order by 目标"):
        w = mapping.get(w, w) if w not in meta else w
        if w in meta:
            sw[w].append((o, y, m))
        else:
            issues.append(["无对应汉字", o])
    for t, p in query("select 目标,候选音 from 读音附注 order by 目标,候选音"):
        notes[t].append(p)
    sums = dict(query("select 相对路径,SHA256 from 资源清单"))
    for w, o, era, path, source, lic in query("select * from 字形关联 order by 相对路径"):
        if w not in meta:
            continue
        fn = "cs_g_" + sums[path][:26] + ".svg"
        location = (S / path).resolve()
        assert location.is_relative_to(S) and location.suffix == ".svg"
        media[fn] = location
        credits[fn] = [source, lic, path]
        glyph[w].append((era, fn, o, source))
    for fn, p in media.items():
        b = p.read_bytes()
        assert sha(b) == sums[credits[fn][2]]
        tree = etree.fromstring(b)
        assert tree.tag.endswith("svg") and not re.search(
            rb"<(?:script|foreignObject)\b|(?:href|src)=[\x22\x27](?:https?:|javascript:)", b, re.I
        )
    for fname in ["AnimCJK-简体笔顺图形.txt", "makemeahanzi-graphics.txt"]:
        rel = "03_笔顺与结构/" + fname
        assert sha((S / rel).read_bytes()) == sums[rel]
        for line in (S / rel).open(encoding="utf8"):
            if not line.strip():
                continue
            obj = json.loads(line)
            w = obj["character"]
            d = obj["strokes"]
            if w in meta and d and all(d):
                strokes[w].append((d, fname))
    text = (S / "03_笔顺与结构/GF0023.txt").read_text(encoding="utf8")
    gf = {
        w: b
        for w, n, b, u in re.findall(r"(?m)^(.)\s+(\d+)画\s*([1-5]+)\s+\d{4}\s+([0-9A-F]{5})", text)
        if len(b) == int(n) and ord(w) == int(u, 16)
    }
    print(
        "古字形", len(media), "说文", sum(map(len, sw.values())), "笔顺字", len(strokes), flush=True
    )


def character(w):
    n, r, b, src = meta[w]
    code = gf.get(w) or (
        (b or "").translate(str.maketrans("hspnz", "12345")) if src == "原整理字表" else ""
    )
    valid = bool(re.fullmatch("[1-5]+", code))
    opts = strokes[w]
    votes = [len(d) for d, _ in opts] + ([len(code)] if valid else []) + ([n] if n else [])
    freq = C.Counter(votes)
    best = max(freq.values(), default=0)
    wins = [z for z in freq if freq[z] == best]
    cnt = len(gf[w]) if w in gf else (wins[0] if best >= 2 and len(wins) == 1 else None)
    if w in {"着", "将", "育", "行", "木", "一", "大", "皖"}:
        assert (
            cnt == {"着": 11, "将": 9, "育": 8, "行": 6, "木": 4, "一": 1, "大": 3, "皖": 12}[w]
        ), (w, cnt, votes)
    if n != cnt:
        issues.append(["笔画核对", w, n, cnt])
        stats["笔画差异"] += 1
    tail = ""
    block = ""
    pic = ""
    if glyph[w]:
        stats["有古字形汉字"] += 1
        for era in ["甲骨文", "金文", "小篆"]:
            g = [(fn, o, source) for e, fn, o, source in glyph[w] if e == era]
            if not g:
                continue
            pic += (
                f'<small>{era} · {len(g)} 例</small><div class="grid">'
                + "".join(
                    f'<img src="{fn}" alt="{h(o)} · {era}" title="{h(o)} · {source}">'
                    for fn, o, source in g
                )
                + "</div>"
            )
        tail += section("字形演变", pic)
    for o, y, m in sw[w]:
        stats["原训"] += 1
        tail += section(
            "《说文解字》原训" + (" · " + o if o != w else ""), '<p class="quote">' + h(y) + "</p>"
        ) + section("白话释义", para(m))
    return (
        cnt,
        "　".join(filter(None, [str(r) + "部" if r else "", f"{cnt} 画" if cnt else ""])),
        tail,
    )


def question(label, items):
    if not items:
        return ""
    text = '<div class="cap">' + label + "</div>"
    for x in items:
        main, _, hint = x.partition("\n")
        hint = hint.removeprefix("提示：")
        sound = ""
        if label == "看拼音写字" and hint:
            p, _, hint = hint.partition(" · ")
            sound = '<div class="sound">' + h(p) + "</div>"
        text += (
            '<div class="ask">'
            + sound
            + '<div class="lead">'
            + h(main).replace("＿", '<span class="blank">＿</span>')
            + "</div>"
            + ('<div class="hint">' + h(hint) + "</div>" if hint else "")
            + "</div>"
        )
    return text


def fields(row):
    t, k, w, s, f, r = row
    a = json.loads(s)
    ex = a["练习"]
    assert all(x["题面"] and x["答案"] for x in ex)
    single = r == "仅认读"
    end = info = ""
    cnt = None
    if k == "汉字":
        cnt, info, end = character(w)
    if k == "歇后语":
        front = question("接后句", [x["题面"] for x in ex if x["方向"] == "接后句"])
        rev = question("回忆前句", [x["题面"] for x in ex if x["方向"] == "回忆前句"])
        ans = (
            '<div class="word">'
            + h(w)
            + "</div>"
            + "".join('<div class="sound">' + h(b) + "</div>" for b in a["b"])
            + section("含义", para(a.get("m")).replace("<p>", "<p>" + badge(t, 1, "义项"), 1))
        )
    else:
        han = k == "汉字"
        title = "看字词读音" if single else ("看字读音辨义" if han else "看原文说含义")
        word = '<div class="word' + (" big" if han else "") + '">' + h(w) + "</div>"
        front = '<div class="cap">' + title + "</div>" + word
        prompts = []
        if not single:
            for x in ex:
                txt = x["题面"]
                orig = txt
                if han:
                    txt = re.sub(r" · \d+画(?=\n|$)", f" · {cnt}画" if cnt else "", txt)
                    if txt != orig:
                        issues.append(["修正笔画提示", w, orig, txt])
                        stats["修正题面"] += 1
                prompts.append(txt)
        rev = question("看拼音写字" if han else "看释义写原文", prompts)
        sound = C.defaultdict(list)
        for z in a.get("s", []):
            sound[z[0]].append(z[1:])
        py = "　".join(a.get("仅认读") or [p for p in sound if p])
        ans = (
            word
            + ('<div class="sound">' + h(py) + "</div>" if py else "")
            + ('<div class="meta">' + h(info) + "</div>" if info else "")
        )
        if han and len(sound) > 1:
            ans += (
                '<div class="soft">读音对照　'
                + h("　".join(p + "（" + v[0][1] + "）" for p, v in sound.items()))
                + "</div>"
            )
        indices = C.defaultdict(list)
        for i, z in enumerate(a.get("s", []), 1):
            indices[z[0]].append(i)
        for p, v in sound.items():
            lines = ""
            for j, z in enumerate(v, 1):
                i = indices[p][j - 1]
                desc = z[0]
                eg = z[-1]
                coll = z[1] if han else ""
                lines += (
                    "<p>"
                    + (f"<small>{j:02}　</small>" if len(v) > 1 else "")
                    + ("<b>" + h(coll) + "</b>" + badge(t, i, "组词", True) + "　" if coll else "")
                    + badge(t, i, "义项", han)
                    + h(desc)
                    + "</p>"
                    + ('<div class="eg">' + h(eg) + "</div>" if eg else "")
                )
            ans += section(p if len(sound) > 1 and p else "释义与用法", lines)
        if a.get("a"):
            ans += section("字词解释", para(a["a"]))
        if a.get("alt"):
            ans += section("相关说法", para("、".join(a["alt"])))
        extra = "".join(para(key + "　" + val) for key, val in a.get("t", {}).items())
        for v in json.loads(f):
            if v[0] == "本调与例词轻声分列":
                extra += para(v[1][1] + "：" + "、".join(" ".join(z) for z in v[1][3]))
            if v[0] == "本调、变调或轻声差异":
                extra += para("另见标音：" + "、".join(" ".join(z) for z in v[2]))
        ans += section("变调与轻声", extra)
        if notes[t]:
            ans += (
                '<div class="warn"><b>待核读音</b>'
                + "".join(para("可能存在读音 " + p + "。") for p in notes[t])
                + "</div>"
            )
        ans += end
    assert (
        front
        and ans
        and bool(rev) != single
        and "不作必答" not in ans
        and "\x1f" not in front + rev + ans
    )
    return [h(w), front, rev, ans, str(t)]


def run():
    prepare()
    ordered = C.defaultdict(list)
    order = dict(query("select 目标,原试序 from 排序参考"))
    qq = C.defaultdict(list)
    for t, q, a in query("select 目标,题面,答案 from 学习题 order by 目标,题序"):
        qq[t].append((q, a))
    for row in query("select 目标,类别,条目,学习稿,分音说明,范围 from 实用版正文"):
        if row[1] in plan:
            assert [(x["题面"], x["答案"]) for x in json.loads(row[3])["练习"]] == qq[row[0]], row[
                0
            ]
            ordered[row[1]].append(row)
    now = time.time()
    db = sqlite3.connect(":memory:")
    cur = db.cursor()
    ids = itertools.count(int(now * 1000) - 500000)
    root = "重拾中文"
    base = 1840700000
    genanki.Package([genanki.Deck(base, root)]).write_to_db(cur, now, ids)
    manifest = []
    pos = 0
    for i, (k, (total, n, size)) in enumerate(plan.items(), 1):
        name = root + "::" + k
        pid = base + i * 100
        genanki.Deck(pid, name).write_to_db(cur, now, ids)
        mod = model(k, i)
        rows = sorted(ordered[k], key=lambda r: order[r[0]])
        assert len(rows) == total
        for j in range(n):
            lo = j * size + 1
            hi = (j + 1) * size if j < n - 1 else total
            path = f"{name}::{lo:05}-{hi:05}"
            batch = genanki.Deck(pid + j + 1, path)
            num = 0
            for r in rows[lo - 1 : hi]:
                pos += 1
                fs = fields(r)
                note = genanki.Note(
                    model=mod,
                    fields=fs,
                    guid=genanki.guid_for("CSCN-1", k, str(r[0])),
                    tags=["重拾中文::" + k] + (["仅认读"] if not fs[2] else []),
                    due=pos,
                )
                batch.add_note(note)
                num += len(note.cards)
                assert len(note.cards) == 1 + bool(fs[2])
            batch.write_to_db(cur, now, ids)
            db.commit()
            assert (
                cur.execute("select count(*) from cards where did=?", (batch.deck_id,)).fetchone()[
                    0
                ]
                == num
            )
            manifest.append([path, hi - lo + 1, num])
    assert pos == 104788 and sum(m[2] for m in manifest) == 208641 and len(manifest) == 38

    assert cur.execute("pragma integrity_check").fetchone()[0] == "ok"
    raw = db.serialize()
    db.close()
    lic = S / "05_来源与授权"
    media["_cs_credits.json"] = js(credits).encode()
    media["_cs_sources.txt"] = (
        "\n".join(str(tuple(r)) for r in query("select * from 资料来源"))
        + "\n个人学习用。白话释义为辅助阅读。\n"
        + "\n".join(
            (lic / n).read_text(encoding="utf8", errors="replace")
            for n in [
                "古文字-LICENSES.md",
                "AnimCJK-Arphic许可.txt",
                "AnimCJK-仓库许可.txt",
                "xinhua-LICENSE.txt",
                "说文-LICENSE.txt",
                "pinyin-data-LICENSE.txt",
                "phrase-pinyin-LICENSE.txt",
            ]
        )
    ).encode()
    with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED, compresslevel=5) as z:
        z.writestr("collection.anki2", raw)
        index = {}
        for idx, (fn, b) in enumerate(sorted(media.items())):
            index[str(idx)] = fn
            z.writestr(str(idx), b.read_bytes() if isinstance(b, Path) else b)
        z.writestr("media", js(index))
    print("封包", out.stat().st_size, flush=True)


if __name__ == "__main__":
    run()
