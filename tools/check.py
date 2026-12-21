"""检查《重拾中文》v3；可选第二份卡包作为对照。Python 3.11+。"""

import argparse
import hashlib
import json
import re
import sqlite3
import zipfile
from collections import Counter
from xml.etree import ElementTree


def require(ok, message):
    if not ok:
        raise ValueError(message)


def scan(path):
    with zipfile.ZipFile(path) as package:
        require(package.testzip() is None, "压缩包校验失败")
        media = json.loads(package.read("media"))
        require(len(set(media.values())) == len(media), "存在重复的媒体名称")
        require(
            set(package.namelist()) == set(media) | {"media", "collection.anki2"},
            "包内文件不匹配",
        )
        pictures = {}
        for key, name in media.items():
            data = package.read(key)
            if name in ("_cs_credits.json", "_cs_sources.txt"):
                require(data, "缺少署名资料")
                continue
            require(re.fullmatch(r"cs_g_[a-f0-9]{26}\.svg", name), name)
            digest = hashlib.sha256(data).hexdigest()
            require(name[5:-4] == digest[:26], name)
            require(ElementTree.fromstring(data).tag.endswith("svg"), name)
            pictures[name] = digest
        db = sqlite3.connect(":memory:")
        db.deserialize(package.read("collection.anki2"))
    require(db.execute("pragma integrity_check").fetchone()[0] == "ok", "数据库不完整")
    require(
        db.execute("select count(*) from revlog").fetchone()[0] == 0, "包含复习记录"
    )
    require(
        not db.execute(
            "select 1 from cards where reps or lapses or type or queue limit 1"
        ).fetchone(),
        "含学习进度",
    )
    models, decks = db.execute("select models,decks from col").fetchone()
    templates = {
        k: (m["css"], [(t["qfmt"], t["afmt"]) for t in m["tmpls"]])
        for k, m in json.loads(models).items()
    }
    deck_names = {k: v["name"] for k, v in json.loads(decks).items()}
    notes, refs = {}, set()
    tags = 0
    for guid, mid, flds in db.execute("select guid,mid,flds from notes"):
        require(guid not in notes, "重复的笔记标识")
        notes[guid] = (mid, hashlib.sha256(flds.encode()).digest())
        refs.update(re.findall(r'<img src="([^"]+)"', flds))
        require("逐笔演示" not in flds and "cs_s_" not in flds, "不应包含逐笔演示")
        tags += flds.count('class="cs-eval ')
    cards = Counter(
        db.execute(
            "select n.guid,c.did,c.ord,c.due from cards c left join notes n on c.nid=n.id"
        )
    )
    db.close()
    counts = (
        len(notes),
        sum(cards.values()),
        len({c[1] for c in cards}),
        len(pictures),
        tags,
    )
    print(path, "笔记、卡片、末级牌组、图片、褒贬标注：", counts)
    require(counts == (104788, 208641, 38, 17671, 2876), "数量与完整 v3 不符")
    require(refs == set(pictures), "卡片引用与图片清单不符")
    return {
        "笔记": notes,
        "卡片": cards,
        "图片": pictures,
        "模板": templates,
        "牌组": deck_names,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package")
    parser.add_argument("reference", nargs="?")
    args = parser.parse_args()
    current = scan(args.package)
    if args.reference:
        other = scan(args.reference)
        errors = {
            k: sum(
                current[k].get(i) != other[k].get(i)
                for i in set(current[k]) | set(other[k])
            )
            for k in current
        }
        print("比较差异数：", errors)
        require(not any(errors.values()), "重建结果与对照包有差异")
