"""用公开的汉字源包离线制卡；输入和输出分别为 ZIP、APKG。"""

import argparse
import collections
import hashlib
import html
import itertools
import json
from pathlib import Path
import re
import sqlite3
import time
import zipfile
from xml.etree import ElementTree

import genanki


TITLE = "重拾中文 · 汉字预览"
BASE = 1892278100


def faces(row):
    esc = html.escape
    word = row["字"]
    large = '<div class="word big">' + esc(word) + "</div>"
    read = '<div class="cap">读出这个字，试着组词</div>' + large
    answer = large + '<div class="sound">' + esc("　".join(row["读音"])) + "</div>"
    if row["部首笔画"]:
        answer += '<div class="meta">' + esc(row["部首笔画"]) + "</div>"
    write = ""
    for py, words in row["读音"].items():
        if not words:
            continue
        answer += "<p><b>" + esc(py) + "</b>　" + esc("、".join(words)) + "</p>"
        if not write:
            hints = "　".join(w.replace(word, "＿") for w in words[:3])
            write = (
                '<div class="cap">看拼音，补全词语</div><div class="sound">'
                + esc(py)
                + '</div><div class="ask lead">'
                + esc(hints)
                + "</div>"
                + '<div class="meta">'
                + esc(row["部首笔画"])
                + "</div>"
            )
    if row["字形"]:
        answer += "<section><h3>字形演变</h3>"
        for era in ("甲骨文", "金文", "小篆"):
            images = [x for x in row["字形"] if x["时代"] == era]
            if images:
                answer += f'<small>{era} · {len(images)} 例</small><div class="grid">'
                for image in images:
                    answer += '<img src="{}" alt="{}">'.format(
                        esc(image["文件"]), esc(image["字头"] + " · " + era)
                    )
                answer += "</div>"
        answer += "</section>"
    for original, text in row["原训"]:
        answer += (
            "<section><h3>《说文解字》原训 · "
            + esc(original)
            + '</h3><p class="quote">'
            + esc(text)
            + "</p></section>"
        )
    return [esc(word), read, write, answer]


def build(source, out):
    if out.suffix != ".apkg" or out.exists():
        raise ValueError("请使用未占用的 .apkg 文件名")
    with zipfile.ZipFile(source) as z:
        rows = [json.loads(s) for s in z.read("hanzi.jsonl").splitlines()]
        if not rows or len({row["字"] for row in rows}) != len(rows):
            raise ValueError("数据为空或存在重复字")
        names = {item["文件"] for r in rows for item in r["字形"]}
        media = {}
        for name in sorted(names):
            data = z.read("svg/" + name)
            if name != "cs_g_" + hashlib.sha256(data).hexdigest()[:26] + ".svg":
                raise ValueError("图片与文件名不符")
            for node in ElementTree.fromstring(data).iter():
                if node.tag.split("}")[-1] not in ("svg", "path", "g") or any(
                    k.lower().startswith("on")
                    or k.endswith("href")
                    or "url(" in v.lower()
                    for k, v in node.attrib.items()
                ):
                    raise ValueError("不支持的图片元素：" + name)
            media[name] = data
        media["_rc_hanzi_notices.txt"] = z.read("NOTICES.txt")
        media["_rc_hanzi_credits.json"] = z.read("credits.json")
    templates = [
        dict(
            name=label,
            qfmt="{{#"
            + field
            + '}}<div class="z">{{'
            + field
            + "}}</div>{{/"
            + field
            + "}}",
            afmt='<div id="answer" class="z">{{答案}}</div>',
        )
        for label, field in [("认读", "正题"), ("书写", "反题")]
    ]
    model = genanki.Model(
        BASE + 100,
        TITLE,
        fields=[dict(name=f) for f in ("汉字", "正题", "反题", "答案")],
        templates=templates,
        css=Path(__file__).with_name("card.css").read_text(encoding="utf8"),
    )
    db = sqlite3.connect(":memory:")
    cur = db.cursor()
    now = time.time()
    ids = itertools.count(int(now * 1000) - 50000)
    genanki.Package([genanki.Deck(BASE, TITLE)]).write_to_db(cur, now, ids)
    expected = 0
    for start in range(0, len(rows), 1000):
        end = len(rows) if len(rows) - start < 1500 else start + 1000
        deck = genanki.Deck(BASE + 1 + start // 1000, f"{TITLE}::{start+1:05}-{end:05}")
        for pos, row in enumerate(rows[start:end], start + 1):
            fields = faces(row)
            note = genanki.Note(
                model=model,
                fields=fields,
                due=pos,
                guid=genanki.guid_for("rc-hanzi-preview-1", row["字"]),
            )
            expected += 1 + bool(fields[2])
            deck.add_note(note)
        deck.write_to_db(cur, now, ids)
        if end == len(rows):
            break
    db.commit()
    if (
        db.execute("select count(*) from cards").fetchone()[0] != expected
        or db.execute("pragma integrity_check").fetchone()[0] != "ok"
    ):
        raise ValueError("卡片数量或数据库校验失败")
    with zipfile.ZipFile(out, "x", zipfile.ZIP_DEFLATED) as package:
        package.writestr("collection.anki2", db.serialize())
        package.writestr("media", json.dumps(dict(enumerate(media))))
        for i, data in enumerate(media.values()):
            package.writestr(str(i), data)
    db.close()
    print("汉字", len(rows), "卡片", expected, "图片", len(names))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    build(args.source, args.out)
