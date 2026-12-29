"""Independent PubMed search and bounded selection for the rhinology edition."""
from __future__ import annotations

import html
import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import unquote, urlencode

import requests
import yaml

from scripts.fetch_pubmed import EUTILS_BASE, _parse_article
from scripts.llm_classify import classify_paper

LOGGER = logging.getLogger(__name__)
CONFIG = Path(__file__).resolve().parents[1] / "config" / "rhinology.yaml"


def load_config():
    return yaml.safe_load(CONFIG.read_text(encoding="utf-8"))


def build_query(config: dict, issue: date) -> str:
    start = issue - timedelta(days=int(config["lookback_days"]) - 1)
    parts = [
        f'"{term}"[{tag}]'
        for key, tag in (("terms", "tiab"), ("title_terms", "ti"), ("journals", "jour"))
        for term in config[key]
    ]
    return (
        "(" + " OR ".join(parts) + ")"
        f" AND ({start:%Y/%m/%d}[crdt] : {issue:%Y/%m/%d}[crdt])"
        ' NOT ("Retracted Publication"[pt] OR "Retraction of Publication"[pt]'
        ' OR "Published Erratum"[pt])'
    )


def _request(endpoint: str, **params) -> bytes:
    # POST keeps long search strings and optional NCBI keys out of URLs/logs.
    data = {"db": "pubmed", "tool": "ent_paper_monitor", **params}
    if os.getenv("NCBI_API_KEY"):
        data["api_key"] = os.environ["NCBI_API_KEY"]
    for attempt in range(3):
        time.sleep(0.4 if not attempt else 2 ** attempt)
        try:
            response = requests.post(f"{EUTILS_BASE}/{endpoint}.fcgi", data=data, timeout=(6, 28))
            response.raise_for_status()
            return response.content
        except requests.RequestException as exc:
            if attempt == 2 or (exc.response is not None and exc.response.status_code in {400, 401, 403}):
                raise
    raise RuntimeError("PubMed unavailable")


def fetch_records(query: str, limit: int) -> tuple[list[dict], int]:
    import json

    result = json.loads(_request("esearch", term=query, retmode="json", retmax=limit))["esearchresult"]
    if result.get("error") or result.get("errorlist", {}).get("fieldsnotfound"):
        raise ValueError("Invalid PubMed search")
    ids, count = result["idlist"], int(result["count"])
    if len(ids) != min(limit, count):
        raise ValueError("Incomplete PubMed search response")
    papers = []
    for start in range(0, len(ids), 100):
        root = ET.fromstring(_request("efetch", id=",".join(ids[start:start+100]), retmode="xml"))
        if root.find(".//ERROR") is not None:
            raise ValueError("PubMed returned an error instead of citations")
        for article in root.findall("./PubmedArticle"):
            paper = _parse_article(article)
            if not paper or not paper.pmid or not paper.title:
                continue
            types = [node.text or "" for node in article.findall(".//PublicationType")]
            row = paper.to_dict()
            row["publication_types"] = types
            # For new records prefer the electronic date, without inventing a day for print issues.
            published = article.find("./MedlineCitation/Article/ArticleDate[@DateType='Electronic']")
            if published is None:
                published = article.find("./MedlineCitation/Article/Journal/JournalIssue/PubDate")
            if published is not None:
                row["pub_date"] = "-".join(published.findtext(k) for k in ("Year", "Month", "Day")
                                           if published.findtext(k)) or published.findtext("MedlineDate", "")
            papers.append(row)
    if ids and not papers:
        raise ValueError("No usable records in PubMed response")
    LOGGER.info("Independent rhinology search: %d hits, %d records", count, len(papers))
    return papers, count


def identifiers(paper: dict) -> set[str]:
    keys = set()
    if paper.get("pmid"):
        keys.add("pmid:" + str(paper["pmid"]))
    url = unquote(paper.get("url", "").strip()).casefold()
    if match := re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)", url):
        keys.add("pmid:" + match.group(1))
    doi = (paper.get("doi") or (url if "doi.org/" in url else "")).strip().casefold()
    if doi:
        keys.add("doi:" + re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", doi))
    title = re.sub(r"\W", "", paper.get("title","").casefold())
    if len(title) >= 36:
        keys.add("title:" + title)
    return keys


def recent_ids(docs: Path, issue: date) -> set[str]:
    # Include historical issues from before data-pmid was added.
    keys = set()
    for path in docs.glob("rhinology_????-??-??.html"):
        day = date.fromisoformat(path.stem.removeprefix("rhinology_"))
        if not 0 < (issue - day).days <= 35:
            continue
        content = path.read_text(encoding="utf-8")
        keys.update("pmid:" + v for v in re.findall(r'data-pmid="(\d+)"', content))
        for link in re.findall(r'href="(https://(?:doi\.org|pubmed\.ncbi\.nlm\.nih\.gov)/[^"]+)"', content):
            keys.update(identifiers({"url": html.unescape(link)}))
        for title in re.findall(r'<h2[^>]*>([^<]*)</h2>', content):
            keys.update(identifiers({"title": html.unescape(title)}))
    return keys
