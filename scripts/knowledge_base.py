"""Build and search a private, read-only snapshot of a Zotero personal library."""

import argparse
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import urlencode

from reading_sessions import paper_children, read_json, regular, write_json
from zotero_notes import Client, KEY_PATTERN, ZoteroError, friendly_error, plain_text, source_links


FORMAT = "zotero-reading-kb"
SCHEMA = 1
CATALOG = "catalog.json"
REPORT_TAG = "AI阅读报告"
PDF_LINK = re.compile(r"zotero://open-pdf/library/items/([A-Z0-9]{8})\?page=([1-9][0-9]{0,5})(?:&.*)?\Z")
LEGACY_ROW = re.compile(r"^- \*\*(.*?)\*\*\s*｜.*?\[打开\]\(zotero://select/library/items/([A-Z0-9]{8})\)$")
WORDS = re.compile(r"[\u3400-\u9fff]+|(?:(?![\u3400-\u9fff])[^\W_])+")
STOP = set("a an the at of for on to by and or with in from is are using based how find papers paper about".split())
WEIGHTS = {"title": 3.0, "abstract": 1.5, "tags": 1.4, "report": 0.8, "card": 1.1}


def tags(data):
    return sorted({tag["tag"] for tag in data.get("tags", []) if tag.get("tag")})


def url(key):
    return f"zotero://select/library/items/{key}"


def read_pages(client, resource, **filters):
    rows, seen = [], set()
    version = None
    while True:
        params = urlencode({"limit": 100, "start": len(rows), **filters})
        page, headers = client.request("GET", f"users/0/{resource}?{params}", timeout=45)
        if not isinstance(page, list):
            raise ValueError("Zotero 没有返回可用的个人文库列表。")
        page_version = headers.get("Last-Modified-Version")
        if rows and version != page_version:
            raise ValueError("分页期间 Zotero 文库发生变化。同步完成后重试。")
        version = page_version
        for row in page:
            data = row["data"]
            key = data.get("key", row.get("key", ""))
            if not KEY_PATTERN.fullmatch(key) or key in seen:
                raise ValueError("Zotero 返回了无效或重复的条目。请重新读取。")
            seen.add(key)
            rows.append(row)
        total = headers.get("Total-Results")
        if len(page) < 100 or total is not None and len(rows) >= int(total):
            if total is not None and len(rows) != int(total):
                raise ValueError("Zotero 返回的分页数量与文库总数不一致。请重新读取。")
            return rows, version


def report_record(row):
    data = row["data"]
    html = data.get("note") or ""
    text = plain_text(re.sub(r"</(?:p|div|li|h[1-6])>", " ", html, flags=re.I))
    pages = set()
    for link in source_links(html):
        match = PDF_LINK.fullmatch(link) if link else None
        if match and KEY_PATTERN.fullmatch(match[1]):
            pages.add((match[1], int(match[2])))
    return {"key": data["key"], "text": text[:16000],
            "pdf_pages": [{"attachment_key": key, "page": page,
                           "url": f"zotero://open-pdf/library/items/{key}?page={page}"}
                          for key, page in sorted(pages)]}


def is_report(data):
    return data.get("itemType") == "note" and not data.get("deleted") and REPORT_TAG in tags(data)


def read_library(client):
    papers, v1 = read_pages(client, "items/top")
    collections, v2 = read_pages(client, "collections")
    notes, v3 = read_pages(client, "items", itemType="note", tag=REPORT_TAG)
    if len({v for v in (v1, v2, v3) if v is not None}) > 1:
        raise ValueError("题录、分类与报告来自不同的文库版本。同步完成后重试。")
    reports = defaultdict(list)
    for row in notes:
        data = row["data"]
        if data.get("parentItem") and is_report(data):
            reports[data["parentItem"]].append(report_record(row))
    items = {}
    for row in papers:
        data = row["data"]
        if regular(row) and data.get("title"):
            key = data["key"]
            items[key] = {"title": data["title"], "abstract": plain_text(data.get("abstractNote") or ""),
                          "tags": tags(data), "collections": data.get("collections") or [],
                          "date": data.get("date") or "", "doi": data.get("DOI") or "",
                          "reports": sorted(reports[key], key=lambda r: r["key"])}
    identities = {r.get("library", {}).get("id") for r in papers + collections + notes} - {None, 0, "0"}
    if len(identities) > 1:
        raise ValueError("Zotero 返回了多个文库的资料。请确认当前个人文库。")
    return {"format": FORMAT, "schema": SCHEMA, "captured_at": datetime.now(timezone.utc).isoformat(),
            "library_id": next(iter(identities), None),
            "library_version": v1, "items": items,
            "collections": {r["data"]["key"]: {"name": r["data"]["name"],
                                               "parent": r["data"].get("parentCollection") or None}
                            for r in collections if not r["data"].get("deleted")}}


def read_catalog(path):
    data = read_json(path)
    if (not isinstance(data, dict) or data.get("format") != FORMAT or data.get("schema") != SCHEMA
            or not isinstance(data.get("items"), dict) or not isinstance(data.get("collections"), dict)
            or not isinstance(data.get("captured_at"), str)):
        raise ValueError(f"无法识别知识库快照 {path}。请选择正确目录或重新建库。")
    return data


def legacy_items(directory):
    path = directory / "报告总索引.md"
    if not path.is_file():
        return {}
    items = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        match = LEGACY_ROW.fullmatch(line)
        if match and KEY_PATTERN.fullmatch(match[2]):
            parts = line.split("｜", 3)
            summary = parts[3].rsplit("｜[打开]", 1)[0] if len(parts) == 4 else ""
            items[match[2]] = {"title": match[1].removeprefix("论文阅读报告："), "legacy_summary": summary}
    return items


def read_cards(directory, items):
    cards = defaultdict(list)
    for path in sorted((directory / "kb").glob("cards_*.jsonl")):
        for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
            if not line.strip():
                continue
            card = json.loads(line)
            if not isinstance(card, dict) or not isinstance(card.get("key"), str):
                raise ValueError(f"卡片第 {number} 行缺少条目 key：{path.name}")
            if card["key"] in items:
                fields = ("title_zh", "problem", "method", "conditions", "limitations", "keywords_en", "keywords_zh", "results")
                cards[card["key"]].append(json.dumps([card.get(name, "") for name in fields], ensure_ascii=False))
    return {key: " ".join(parts) for key, parts in cards.items()}


def check_correspondence(first, second):
    message = "快照来自不同文库或无法确认同源。请确认当前 Zotero 文库，或为不同文库分别指定目录。"
    first_id, second_id = first.get("library_id"), second.get("library_id")
    if first_id is not None and second_id is not None:
        if first_id != second_id:
            raise ValueError(message)
    elif first["items"] and second["items"] and not (first["items"].keys() & second["items"].keys()):
        raise ValueError(message)


def select_snapshot(directory, cache):
    copies = [(name, read_catalog(path)) for name, path in
              (("本机缓存", cache), ("知识库目录", directory / CATALOG)) if path.is_file()]
    if len(copies) == 2:
        check_correspondence(copies[0][1], copies[1][1])
    if copies:
        return max(copies, key=lambda pair: pair[1]["captured_at"])
    legacy = legacy_items(directory)
    if legacy:
        return "旧报告目录", {"items": legacy, "collections": {}, "captured_at": None}
    raise ValueError("还没有可读的知识库。请打开 Zotero 并运行 kb build，或指定已有知识库目录。")


def collection_path(key, collections):
    names, seen = [], set()
    while key in collections:
        if key in seen:
            raise ValueError("分类包含循环引用。请重新刷新。")
        seen.add(key)
        node = collections[key]
        names.append(node["name"])
        key = node["parent"]
    return " > ".join(reversed(names))


def select_collection(value, collections, descendants):
    value = value.strip().casefold()
    match = [key for key, node in collections.items() if value in
             (key.casefold(), node["name"].casefold(), collection_path(key, collections).casefold())]
    if len(match) != 1:
        raise ValueError("分类不存在或名称有歧义。请用 kb collections 查看完整路径和 key。")
    keys = set(match)
    if descendants:
        while True:
            children = {key for key, node in collections.items() if node["parent"] in keys}
            if children <= keys:
                break
            keys.update(children)
    return keys


def terms(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    output = []
    for word in WORDS.findall(normalized):
        if "\u3400" <= word[0] <= "\u9fff":
            output.extend(word[i:i + 2] for i in range(max(1, len(word) - 1)))
        elif word not in STOP:
            output.append(word.removesuffix("s") if word.isascii() and len(word) > 4 else word)
    return output


def rank(items, cards, query, limit):
    if not query.strip():
        return [(k, []) for k in sorted(items, key=lambda k: (items[k]["title"].casefold(), k))[:limit]]
    query_terms = set(terms(query))
    found, df = {}, Counter()
    for key, row in items.items():
        fields = {"title": row["title"], "abstract": row.get("abstract", ""),
                  "tags": " ".join(row.get("tags", [])), "card": cards.get(key, ""),
                  "report": " ".join(r["text"] for r in row.get("reports", [])) or row.get("legacy_summary", "")}
        matches = {field: Counter(t for t in terms(value) if t in query_terms)
                   for field, value in fields.items() if value}
        all_terms = {term for counts in matches.values() for term in counts}
        if all_terms:
            df.update(all_terms)
            found[key] = matches
    idf = {term: math.log1p((len(items) - count + .5) / (count + .5)) for term, count in df.items()}
    scored = []
    for key, matches in found.items():
        score = sum(WEIGHTS[field] * idf[term] * (1 + .2 * math.log(min(n, 4)))
                    for field, hits in matches.items() for term, n in sorted(hits.items()))
        exact = query.strip().casefold() in items[key]["title"].casefold()
        scored.append((-exact, -score, key, [field for field, counts in matches.items() if counts]))
    scored.sort()
    return [(key, fields) for _, _, key, fields in scored[:limit]]


def show_live(client, key):
    item = client.item(key)["data"]
    if item.get("deleted") or not regular({"data": item}):
        raise ValueError("请指定当前个人文库的有效主条目 key。")
    children = [row for row in paper_children(client, key)
                if row["data"].get("parentItem") == key and not row["data"].get("deleted")]
    return {"key": key, "url": url(key), "title": item.get("title"), "tags": tags(item),
            "collections": item.get("collections", []), "abstract": plain_text(item.get("abstractNote") or ""),
            "reports": [dict(report_record(row), url=url(row["data"]["key"])) for row in children if is_report(row["data"])],
            "pdf_attachments": [{"key": data["key"], "title": data.get("title"),
                                 "url": f"zotero://open-pdf/library/items/{data['key']}"}
                                for data in (row["data"] for row in children) if data.get("contentType") == "application/pdf"]}


def result(args, directory, cache):
    if args.command in ("build", "refresh"):
        target = directory / CATALOG if args.command == "build" else cache
        previous = [read_catalog(path) for path in (directory / CATALOG, cache) if path.is_file()]
        if not previous:
            previous = [{"items": legacy_items(directory)}]
        snapshot = read_library(Client())
        for old in previous:
            check_correspondence(old, snapshot)
        write_json(target, snapshot)
        return {"status": "built" if args.command == "build" else "refreshed", "path": str(target),
                **coverage(snapshot)}
    if args.command == "show" and args.live:
        return {"scope": "已读取实时题录及附属报告，PDF 链接待按需核验", **show_live(Client(), args.key)}
    source, snapshot = select_snapshot(directory, cache)
    items, collections = snapshot["items"], snapshot["collections"]
    status = {"source": source, **coverage(snapshot)}
    if args.command == "status":
        return {**status, "catalog_dir": str(directory), "cache_file": str(cache)}
    if args.command == "collections":
        rows = [{"key": key, "path": collection_path(key, collections)} for key in collections]
        return [r for r in sorted(rows, key=lambda r: r["path"].casefold()) if args.text.casefold() in r["path"].casefold()]
    if args.command == "show":
        if args.key not in items:
            raise ValueError("此条目不在当前快照。可以用 show KEY --live 核对本机 Zotero。")
        return {"scope": source, "key": args.key, "url": url(args.key), **items[args.key]}
    if source == "旧报告目录" and (args.tag or args.collection):
        raise ValueError("旧目录只用于候选检索。标签或分类筛选需要先刷新 Zotero。")
    selected = select_collection(args.collection, collections, args.include_children) if args.collection else None
    eligible = {key: row for key, row in items.items()
                if (not args.tag or any(tag in row.get("tags", []) for tag in args.tag))
                and (selected is None or selected.intersection(row.get("collections", [])))}
    hits = rank(eligible, read_cards(directory, eligible), args.query, args.limit)
    return {"coverage": status, "query": args.query, "eligible_entries": len(eligible),
            "scope": "候选召回。按需回查报告或原文", "results": [
                {"key": key, "url": url(key), "title": row["title"], "matched_fields": fields,
                 "tags": row.get("tags"), "collections": [{"key": c, "path": collection_path(c, collections)}
                                                           for c in row.get("collections", [])],
                 "summary": (row.get("abstract") or row.get("legacy_summary") or "")[:480],
                 "report_links": [url(r["key"]) for r in row.get("reports", [])]}
                for key, fields in hits for row in (eligible[key],)]}


def coverage(snapshot):
    items = snapshot["items"].values()
    return {"captured_at": snapshot["captured_at"], "entries": len(items),
            "with_abstract": sum(bool(row.get("abstract")) for row in items),
            "with_report": sum(bool(row.get("reports")) for row in items),
            "collections": len(snapshot["collections"])}


def main(argv, data_root):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kb-dir", type=Path, help="私人知识库目录，可指定为同步目录")
    parser.add_argument("--cache-dir", type=Path, help="这台设备在同步目录之外的专用缓存目录")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("build", help="从 Zotero 创建或更新便携目录")
    commands.add_parser("refresh", help="只更新本机缓存")
    commands.add_parser("status", help="查看离线快照和覆盖")
    listing = commands.add_parser("collections", help="按路径查找 Zotero 分类")
    listing.add_argument("text", nargs="?", default="")
    search = commands.add_parser("search", help="在快照中召回候选")
    search.add_argument("query", nargs="?", default="")
    search.add_argument("--tag", action="append", help="真实标签，多次指定时任一匹配")
    search.add_argument("--collection", help="分类 key、名称或完整路径")
    search.add_argument("--include-children", action="store_true")
    search.add_argument("--limit", type=int, choices=range(1, 51), default=8, metavar="1-50")
    show = commands.add_parser("show", help="查看条目、报告和原文定位")
    show.add_argument("key")
    show.add_argument("--live", action="store_true")
    args = parser.parse_args(argv)
    if args.command == "show" and not KEY_PATTERN.fullmatch(args.key):
        parser.error("请使用有效的 Zotero 条目 key。")
    if args.command == "search" and args.include_children and not args.collection:
        parser.error("--include-children 需要 --collection。")
    directory = (args.kb_dir or data_root / "knowledge-base").expanduser().resolve()
    cache_id = hashlib.sha256(str(directory).encode()).hexdigest()[:16]
    cache_dir = (args.cache_dir or data_root / ".local" / "kb" / cache_id).expanduser().resolve()
    cache = cache_dir / "metadata.json"
    try:
        if args.command == "refresh" and cache_dir.is_relative_to(directory):
            raise ValueError("请用 --cache-dir 指向知识库目录之外的本机缓存目录。")
        print(json.dumps(result(args, directory, cache), ensure_ascii=False, indent=2))
    except ZoteroError as error:
        print(friendly_error(error), file=sys.stderr)
        return 2
    except (KeyError, OSError, ValueError) as error:
        print(f"知识库操作未完成：{error}", file=sys.stderr)
        return 2
    return 0
