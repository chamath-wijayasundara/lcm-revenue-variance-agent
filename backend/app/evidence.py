from datetime import date
from email import policy
from email.parser import BytesParser
import json
from pathlib import Path
import re

from pypdf import PdfReader
from sqlalchemy import select

from .db import evidence
from .jobs import run_key
from .storage import PrivateStorage

LEGAL_SUFFIX = re.compile(r"\s+(?:inc\.?|ltd\.?|llc|corp\.?|corporation|plc)\s*$", re.I)
QUOTED = re.compile(r"^(?:From:|On .+ wrote:|[- ]*Original Message[- ]*|Best regards\b|Kind regards\b|Thanks,?$|--\s*$)", re.I)


def index_sources(store, root, scope="demo"):
    root = Path(root)
    storage = PrivateStorage(store.files)
    mail = root / "Sample Emails"
    index = json.loads((mail / "index.json").read_text())
    records = []
    for thread in index["threads"]:
        for item in thread["messages"]:
            path = mail / item["eml"]
            with path.open("rb") as stream:
                digest = storage.put(stream)
            message = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
            body = message.get_body(preferencelist=("plain",))
            lines = []
            for line in (body.get_content() if body else "").splitlines():
                if QUOTED.match(line.strip()):
                    break
                if not line.lstrip().startswith(">"):
                    lines.append(line)
            text = re.sub(r"https?://\S+|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}", "[redacted]", "\n".join(lines)).strip()
            attachments = []
            for attachment in item.get("attachments", []):
                relative = attachment.get("path")
                if relative:
                    attachment_path = mail / relative
                    with attachment_path.open("rb") as stream:
                        attachments.append(dict(filename=attachment_path.name, digest=storage.put(stream)))
            records.append(dict(kind="email", title=item["subject"], locator=item["internetMessageId"],
                                thread=thread["conversationId"], date=item["receivedDateTime"][:10],
                                digest=digest, text=text, attachments=attachments))
    for path in sorted((root / "Contracts").glob("*.pdf")):
        with path.open("rb") as stream:
            digest = storage.put(stream)
        for number, page in enumerate(PdfReader(path).pages, 1):
            text = page.extract_text()
            status = "Draft; signature fields are blank" if "Termination" in path.name else "Signature status unverified"
            records.append(dict(kind="pdf", title=path.stem.replace("_", " "), locator=f"Page {number}",
                                thread=None, date=None, digest=digest, text=text, status=status))
    with store.transaction() as conn:
        existing = set(conn.scalars(select(evidence.c.id).where(evidence.c.scope == scope)))
        for record in records:
            key = run_key(scope, record["digest"], record["locator"])[:32]
            if key not in existing:
                conn.execute(evidence.insert().values(id=key, scope=scope, data=record))
                existing.add(key)
    return {"emails": index["messageCount"], "threads": index["threadCount"],
            "pdf_pages": sum(record["kind"] == "pdf" for record in records)}


def retrieve(conn, scope, variance, cutoff, mode, limit=10):
    alias = LEGAL_SUFFIX.sub("", variance["name"]).strip()
    words = alias.split()
    if len(words) > 2:
        aliases = [alias, " ".join(words[:2])]
    else:
        aliases = [alias]
    matcher = re.compile(r"\b(?:" + "|".join(map(re.escape, aliases)) + r")\b", re.I)
    products = set(re.findall(r"[a-z]{4,}", " ".join(variance["products"]).lower()))
    documents = []
    for row in conn.execute(select(evidence).where(evidence.c.scope == scope)).mappings():
        document = dict(row["data"], id=row["id"])
        # Unknown availability is disclosed and only eligible in retrospective runs.
        if (document["date"] is None and mode == "retrospective") or (
            document["date"] is not None and document["date"] <= cutoff
        ):
            documents.append(document)
    matches = [item for item in documents if matcher.search(item["title"] + " " + item["text"])]
    threads = {item["thread"] for item in matches if item["thread"]}
    selected = [item for item in documents if item in matches or item["thread"] in threads]

    def rank(item):
        text = item["title"] + " " + item["text"]
        return (bool(matcher.search(text)), (item["date"] or "")[:7].replace("-", "") == variance["period"],
                len(products.intersection(re.findall(r"[a-z]{4,}", text.lower()))), item["id"])

    ranked = sorted(selected, key=rank, reverse=True)
    return [{key: value for key, value in item.items() if key not in {"digest", "attachments"}} | {
        "text": item["text"][:2500]} for item in ranked[:limit]]
