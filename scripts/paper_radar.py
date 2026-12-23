"""Read-only deduplication and venue counts for new-paper recommendations."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from difflib import SequenceMatcher
import html
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib.parse import unquote

from knowledge_base import read_pages
from reading_sessions import regular, write_json
from zotero_notes import Client, ZoteroError, friendly_error

def normal(value):
    value = unicodedata.normalize("NFKC", html.unescape(str(value or ""))).casefold()
    return " ".join("".join(c if c.isalnum() else " " for c in value).split())

def doi(value):
    value = unquote(str(value or "")).strip().casefold()
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value)
    return value.rstrip(".,;") if re.match(r"^10\.\d{4,9}/\S+$", value) else ""

ARXIV = r"(?:\d{4}\.\d{4,5}|[a-z][a-z.-]+/\d{7})(?:v\d+)?"

def arxiv(value, explicit=False):
    value = unquote(str(value or "")).strip().casefold()
    match = re.search(r"(?:arxiv\s*:\s*|arxiv\.org/(?:abs|pdf)/|10\.48550/arxiv\.)(" + ARXIV + r")", value)
    if not match and explicit:
        match = re.fullmatch("(" + ARXIV + ")", value)
    return re.sub(r"v\d+$", "", match[1]) if match else ""

def record(data):
    return {"title": data.get("title") or "",
            "doi": doi(data.get("DOI") or data.get("doi")),
            "arxiv": (arxiv(data.get("arxiv"), True) or arxiv(data.get("DOI") or data.get("doi"))
                      or arxiv(data.get("url")) or arxiv(data.get("archiveID")) or arxiv(data.get("extra"))),
            "venue": data.get("publicationTitle") or data.get("venue") or data.get("conferenceName") or "",
            "item_type": data.get("itemType") or data.get("item_type") or "",
            "key": data.get("key") or ""}

def read_list(path):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, list) or any(not isinstance(row, dict) or not normal(row.get("title")) for row in data):
        raise ValueError("Expected a JSON array of objects with non-empty titles.")
    return [record(row) for row in data]

def profile_at(path):
    if not path.exists():
        return {}
    obj = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(obj, dict) or not isinstance(obj.get("venue_aliases", {}), dict) or not isinstance(obj.get("exclude_venues", []), list):
        raise ValueError("Invalid radar profile.")
    return obj

def venue_key(value, profile):
    aliases = {normal(key): normal(val) for key, val in profile.get("venue_aliases", {}).items()}
    key = normal(value)
    return aliases.get(key, key)

def live_library(client):
    rows, version = read_pages(client, "items/top")
    identities = {str(r.get("library", {}).get("id")) for r in rows if r.get("library", {}).get("id") not in (None, 0, "0")}
    if len(identities) > 1 or any(r.get("library", {}).get("type") not in (None, "user") for r in rows):
        raise ValueError("Unexpected library identity; use the personal library.")
    return [record(r["data"]) for r in rows if regular(r) and r["data"].get("title")], version

def matching(candidate, row):
    if candidate["doi"] and candidate["doi"] == row["doi"]:
        return "doi"
    if candidate["arxiv"] and candidate["arxiv"] == row["arxiv"]:
        return "arxiv"
    a, b = normal(candidate["title"]), normal(row["title"])
    if a and a == b:
        return "title"
    if min(len(a), len(b)) >= 35:
        if (SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.90 or
                (min(len(a), len(b)) >= 50 and (a.startswith(b + " ") or b.startswith(a + " ")))):
            return "near_title"
    return None

def check(candidates, library, history=(), profile=None):
    profile = profile or {}
    counts = Counter(venue_key(r["venue"], profile) for r in library if r["item_type"] == "journalArticle" and r["venue"])
    excluded = {venue_key(v, profile) for v in profile.get("exclude_venues", [])}
    result, previous = [], []
    for candidate in candidates:
        matches = []
        for source, rows in (("zotero", library), ("history", history), ("candidate", previous)):
            for row in rows:
                reason = matching(candidate, row)
                if reason:
                    matches.append({"source": source, "kind": reason, "title": row["title"], "key": row["key"]})
        journal = venue_key(candidate["venue"], profile)
        if any(m["kind"] != "near_title" for m in matches):
            status = "duplicate"
        elif matches:
            status = "review_version"
        elif journal and journal in excluded:
            status = "excluded_venue"
        else:
            status = "not_found"
        result.append(dict(candidate, status=status, matches=matches, journal_article_count=counts.get(journal, 0)))
        previous.append(candidate)
    return result, dict(counts.most_common())

def main(argv, data_root):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--history", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("inventory", help="Read current library and return journal counts.")
    commands.add_parser("check", help="Read current library and check candidate JSON.").add_argument("candidates", type=Path)
    commands.add_parser("record", help="Record already delivered papers in private history.").add_argument("candidates", type=Path)
    args = parser.parse_args(argv)
    private = data_root / ".local" / "paper-radar"
    path = args.profile or private / "profile.json"
    history_path = args.history or private / "recommended.json"
    try:
        profile = profile_at(path)
        history = read_list(history_path) if history_path.exists() else []
        if args.command == "record":
            delivered = read_list(args.candidates)
            combined = list(history)
            for row in delivered:
                if not any(matching(row, old) for old in combined):
                    combined.append(row)
            write_json(history_path, combined)
            result = {"status": "history_recorded", "added": len(combined) - len(history), "total": len(combined)}
        else:
            library, version = live_library(Client())
            candidates = read_list(args.candidates) if args.command == "check" else []
            checked, counts = check(candidates, library, history, profile)
            result = {"status": "live_checked", "checked_at": datetime.now(timezone.utc).isoformat(),
                      "library_version": version, "library_items": len(library),
                      "journal_counts": counts, "exclude_venues": profile.get("exclude_venues", []), "candidates": checked}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except ZoteroError as error:
        print(friendly_error(error), file=sys.stderr)
    except (KeyError, OSError, ValueError, TypeError) as error:
        print(f"Paper radar failed: {error}", file=sys.stderr)
    return 2
