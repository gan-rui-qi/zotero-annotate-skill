#!/usr/bin/env python3
"""Write Zotero highlights + comments from a JSON plan, via the Zotero 10.x local API.

The local API is HTTP on 127.0.0.1:23119. Writes require a key obtained from
``POST /api/local/authorize`` (Zotero shows an approval dialog). Pass the key as
``?key=...`` -- header-based auth is rejected by the local server.
"""

from __future__ import annotations

import argparse
import json
import string
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

try:
    import pymupdf
except ImportError:  # pragma: no cover - exercised only without the dependency
    pymupdf = None

API = "http://127.0.0.1:23119/api"
USER = API + "/users/0"
DEFAULT_APP = "zotero-annotate"

# Zotero's canonical highlight colours.
COLORS = {
    "yellow": "#ffd400",
    "red": "#ff6666",
    "green": "#5fb236",
    "blue": "#2ea8e5",
    "purple": "#a28ae5",
    "magenta": "#e56eee",
    "orange": "#f19837",
    "gray": "#aaaaaa",
}

# Default semantic: red = whole-paper key point, yellow = section key point,
# blue = key formula or definition.
DEFAULT_SEMANTICS = {"red": "全文重点", "yellow": "章/节重点", "blue": "关键公式", "green": "图表与呼应"}


class ZoteroError(RuntimeError):
    """Anything that should stop the run and be shown to the user."""


# --------------------------------------------------------------------------- http


def _header(headers: dict[str, str], name: str) -> str | None:
    """Case-insensitive header lookup; urllib preserves the server's casing."""
    lowered = name.lower()
    for key, value in headers.items():
        if key.lower() == lowered:
            return value
    return None


def request(
    url: str,
    *,
    data: bytes | None = None,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    timeout: int = 30,
) -> tuple[int, dict[str, str], bytes]:
    merged = {"Zotero-API-Version": "3"}
    if headers:
        merged.update(headers)
    req = urllib.request.Request(url, data=data, method=method, headers=merged)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")[:400]
        raise ZoteroError(f"HTTP {exc.code} from {url}: {body}") from None
    except urllib.error.URLError as exc:
        raise ZoteroError(
            f"cannot reach Zotero at {API} ({exc.reason}). Is Zotero running "
            "with Settings > Advanced > 'Allow other applications' enabled?"
        ) from None


def get_json(url: str, **kwargs: Any) -> Any:
    _, _, raw = request(url, **kwargs)
    return json.loads(raw.decode("utf-8"))


def server_id() -> str:
    _, headers, _ = request(f"{USER}/items?limit=1")
    sid = _header(headers, "Zotero-Server-ID")
    if not sid:
        raise ZoteroError("Zotero-Server-ID header missing; is Zotero running?")
    return sid


def authorize(app_name: str = DEFAULT_APP, *, remember: bool = True, timeout: int = 300) -> str:
    """Ask Zotero for an API key. A dialog appears in Zotero and must be approved."""
    sid = server_id()
    body = json.dumps({"appName": app_name, "remember": remember}).encode()
    _, _, raw = request(
        f"{API}/local/authorize",
        data=body,
        method="POST",
        headers={"Content-Type": "application/json", "Zotero-Server-ID": sid},
        timeout=timeout,
    )
    payload = json.loads(raw.decode("utf-8"))
    key = payload.get("key")
    if not key:
        raise ZoteroError(f"authorization returned no key: {payload}")
    return key


def find_parent(query: str) -> list[dict[str, Any]]:
    """Return matching library items with their child attachments resolved."""
    from urllib.parse import quote

    items = get_json(f"{USER}/items?q={quote(query)}&qmode=everything&limit=10")
    out = []
    for item in items:
        data = item["data"]
        if data.get("itemType") == "annotation":
            continue  # matches on the quote text, not on a library item
        out.append(
            {
                "key": item["key"],
                "type": data.get("itemType"),
                "title": data.get("title", ""),
                "parent": data.get("parentItem"),
            }
        )
    return out


def attachment_children(attachment_key: str) -> list[dict[str, Any]]:
    """Annotations of one attachment.

    ``/items/<key>/children`` does not return annotation items on the local API,
    so filter the annotation stream instead. The stream is paginated: a single
    ``limit=100`` response silently drops annotations once a library holds more
    than 100 of them.
    """
    items: list[dict[str, Any]] = []
    start = 0
    while True:
        batch = get_json(f"{USER}/items?itemType=annotation&limit=100&start={start}")
        if not batch:
            break
        items.extend(batch)
        start += 100
    return [
        item
        for item in items
        if item["data"].get("parentItem") == attachment_key
    ]


# ------------------------------------------------------------------------ locating


def normalize(word: str) -> str:
    """Lowercase and strip the punctuation PyMuPDF attaches to words."""
    return word.strip(string.punctuation + "“”‘’（）()[]{}.,;:").lower()


def sort_index(page_index: int, rects: list[list[float]], page_height: float) -> str:
    """Zotero's annotationSortIndex: 5-digit page | 6-digit y | 5-digit x.

    Zotero's own reader derives the latter two fields from character offsets, so
    this geometric approximation only affects sidebar ordering, not placement.
    """
    top = max(rect[3] for rect in rects)
    left = min(rect[0] for rect in rects)
    y = int(round((page_height - top) * 100))
    x = int(round(left * 100))
    return f"{page_index:05d}|{y:06d}|{x:05d}"


def to_zotero_rects(rects: list[list[float]], page_height: float) -> list[list[float]]:
    """PyMuPDF uses a top-left origin; Zotero stores bottom-left PDF points."""
    return [
        [round(x0, 2), round(page_height - y1, 2), round(x1, 2), round(page_height - y0, 2)]
        for x0, y0, x1, y1 in rects
    ]


def locate(page: Any, quote: str) -> tuple[list[list[float]], str] | None:
    """Find ``quote`` inside one text block (keeps two-column layouts apart)."""
    wanted = [word for word in (normalize(token) for token in quote.split()) if word]
    if not wanted:
        return None
    blocks: dict[int, list[tuple]] = {}
    for word in page.get_text("words"):
        blocks.setdefault(word[5], []).append(word)
    for block_no in sorted(blocks):
        words = sorted(blocks[block_no], key=lambda w: (w[6], w[7]))
        stream = [normalize(word[4]) for word in words]
        for start in range(len(stream) - len(wanted) + 1):
            if stream[start : start + len(wanted)] != wanted:
                continue
            matched = words[start : start + len(wanted)]
            lines: dict[int, list[tuple]] = {}
            for word in matched:
                lines.setdefault(word[6], []).append(word)
            rects = [
                [
                    round(min(w[0] for w in line), 2),
                    round(min(w[1] for w in line), 2),
                    round(max(w[2] for w in line), 2),
                    round(max(w[3] for w in line), 2),
                ]
                for _, line in sorted(lines.items())
            ]
            text = " ".join(word[4] for word in matched)
            return rects, text
    return None


def load_pdf(path: Path):
    if pymupdf is None:
        raise ZoteroError("PyMuPDF is required: pip install pymupdf")
    if not path.is_file():
        raise ZoteroError(f"PDF not found: {path}")
    return pymupdf.open(path)


# --------------------------------------------------------------------------- plan


def load_plan(path: Path) -> dict[str, Any]:
    """Validate the plan shape before touching a library."""
    plan = json.loads(path.read_text(encoding="utf-8"))
    annotations = plan.get("annotations")
    if not isinstance(annotations, list) or not annotations:
        raise ZoteroError("plan must contain a non-empty 'annotations' list")
    for index, entry in enumerate(annotations):
        label = f"annotations[{index}]"
        if not isinstance(entry, dict):
            raise ZoteroError(f"{label} must be an object")
        for field in ("page", "quote"):
            if field not in entry:
                raise ZoteroError(f"{label} is missing '{field}'")
        if not isinstance(entry["page"], int) or entry["page"] < 1:
            raise ZoteroError(f"{label}.page must be a 1-based integer")
        colour = entry.get("color", "yellow")
        if colour not in COLORS:
            raise ZoteroError(f"{label}.color must be one of {sorted(COLORS)}")
    return plan


def build_items(
    plan: dict[str, Any],
    document: Any,
    attachment: str,
    *,
    skip_existing: set[tuple[int, str]] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Turn plan entries into annotation items; return (items, problems)."""
    items: list[dict[str, Any]] = []
    problems: list[str] = []
    for entry in plan["annotations"]:
        page_index = entry["page"] - 1
        if page_index >= document.page_count:
            problems.append(f"page {entry['page']} outside document")
            continue
        page = document[page_index]
        found = locate(page, entry["quote"])
        if not found:
            problems.append(f"p{entry['page']}: quote not found: {entry['quote'][:50]}")
            continue
        rects, matched = found
        if skip_existing and (entry["page"], normalize(matched)) in skip_existing:
            problems.append(f"p{entry['page']}: already annotated, skipped")
            continue
        height = page.rect.height
        items.append(
            {
                "itemType": "annotation",
                "parentItem": attachment,
                "annotationType": "highlight",
                "annotationAuthorName": "",
                "annotationText": matched,
                "annotationComment": entry.get("comment", ""),
                "annotationColor": COLORS[entry.get("color", "yellow")],
                "annotationPageLabel": str(entry["page"]),
                "annotationSortIndex": sort_index(page_index, to_zotero_rects(rects, height), height),
                "annotationPosition": json.dumps(
                    {"pageIndex": page_index, "rects": to_zotero_rects(rects, height)},
                    separators=(",", ":"),
                ),
                "tags": [],
            }
        )
    return items, problems


def existing_annotations(attachment: str) -> set[tuple[int, str]]:
    seen = set()
    for item in attachment_children(attachment):
        data = item["data"]
        position = json.loads(data.get("annotationPosition", "{}"))
        page = position.get("pageIndex", -1) + 1
        seen.add((page, normalize(data.get("annotationText", ""))))
    return seen


def write_items(items: list[dict[str, Any]], key: str) -> list[str]:
    sid = server_id()
    created = []
    for item in items:
        body = json.dumps([item], ensure_ascii=False).encode()
        _, _, raw = request(
            f"{USER}/items?key={key}",
            data=body,
            method="POST",
            headers={"Content-Type": "application/json", "Zotero-Server-ID": sid},
        )
        payload = json.loads(raw.decode("utf-8"))
        successful = payload.get("successful") or {}
        failed = payload.get("failed") or {}
        if successful:
            created.append(next(iter(successful.values()))["key"])
        else:
            raise ZoteroError(f"annotation rejected: {failed}")
    return created


def delete_annotations(keys: list[str], key: str) -> int:
    """Remove annotations. Zotero requires the item version as a precondition."""
    sid = server_id()
    removed = 0
    for item_key in keys:
        version = get_json(f"{USER}/items/{item_key}")["version"]
        request(
            f"{USER}/items/{item_key}?key={key}",
            method="DELETE",
            headers={"Zotero-Server-ID": sid, "If-Unmodified-Since-Version": str(version)},
        )
        removed += 1
    return removed


# ---------------------------------------------------------------------------- cli


def cmd_items(args: argparse.Namespace) -> int:
    for item in find_parent(args.query):
        print(f"{item['key']:10s} {item['type']:12s} {item['title'][:70]}")
    return 0


def cmd_authorize(args: argparse.Namespace) -> int:
    print(f"Waiting for the Zotero approval dialog (app: {args.app_name}) ...", file=sys.stderr)
    print(authorize(args.app_name, timeout=args.timeout))
    return 0


def _prepare(args: argparse.Namespace):
    plan = load_plan(Path(args.plan))
    document = load_pdf(Path(args.pdf))
    attachment = args.attachment or plan.get("attachment")
    if not attachment:
        raise ZoteroError("pass --attachment KEY or set 'attachment' in the plan")
    skip = existing_annotations(attachment) if args.skip_existing else None
    items, problems = build_items(plan, document, attachment, skip_existing=skip)
    return items, problems


def cmd_plan(args: argparse.Namespace) -> int:
    items, problems = _prepare(args)
    for item in items:
        print(f"OK   p{item['annotationPageLabel']:>3s} {item['annotationColor']} {item['annotationText'][:50]}")
    for problem in problems:
        print(f"WARN {problem}")
    print(f"\n{len(items)} ready, {len(problems)} skipped")
    return 0


def cmd_write(args: argparse.Namespace) -> int:
    items, problems = _prepare(args)
    for problem in problems:
        print(f"WARN {problem}", file=sys.stderr)
    if not items:
        print("nothing to write", file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"dry run: {len(items)} annotations would be written")
        return 0
    keys = write_items(items, args.key)
    for key in keys:
        print(f"created {key}")
    print(f"\nwrote {len(keys)} annotations to {args.attachment}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    annotations = attachment_children(args.attachment)
    print(f"{len(annotations)} annotations on {args.attachment}")
    for item in annotations:
        data = item["data"]
        print(f"  {item['key']:10s} p{data.get('annotationPageLabel'):>3s} {data.get('annotationColor')} "
              f"{data.get('annotationText', '')[:44]}")
    return 0


def cmd_delete(args: argparse.Namespace) -> int:
    annotations = attachment_children(args.attachment)
    if not annotations:
        print("no annotations", file=sys.stderr)
        return 1
    for item in annotations:
        data = item["data"]
        print(f"  {item['key']:10s} p{data.get('annotationPageLabel'):>3s} "
              f"{data.get('annotationColor')} {data.get('annotationText', '')[:44]}")
    if not args.yes:
        print(f"\n{len(annotations)} annotations would be deleted; rerun with --yes")
        return 0
    removed = delete_annotations([item["key"] for item in annotations], args.key)
    print(f"\ndeleted {removed}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="zotero_annotate", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("items", help="search library items and print keys")
    p.add_argument("--query", required=True)
    p.set_defaults(func=cmd_items)

    p = sub.add_parser("authorize", help="obtain a local API key (approve in Zotero)")
    p.add_argument("--app-name", default=DEFAULT_APP)
    p.add_argument("--timeout", type=int, default=300)
    p.set_defaults(func=cmd_authorize)

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--pdf", required=True)
    common.add_argument("--plan", required=True)
    common.add_argument("--attachment", default=None)

    p = sub.add_parser("plan", parents=[common], help="locate quotes without writing")
    p.add_argument("--skip-existing", action="store_true", default=True)
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("write", parents=[common], help="write annotations")
    p.add_argument("--key", required=True, help="local API key from 'authorize'")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--skip-existing", action="store_true", default=True)
    p.set_defaults(func=cmd_write)

    p = sub.add_parser("verify", help="list annotations on an attachment")
    p.add_argument("--attachment", required=True)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("delete", help="delete every annotation on an attachment")
    p.add_argument("--attachment", required=True)
    p.add_argument("--key", required=True, help="local API key from 'authorize'")
    p.add_argument("--yes", action="store_true", help="actually delete")
    p.set_defaults(func=cmd_delete)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ZoteroError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
