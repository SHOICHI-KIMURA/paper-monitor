"""鼻・副鼻腔版。全領域版と鼻科独自検索を統合する。"""
from __future__ import annotations

import logging
import re
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode, urljoin

from jinja2 import Environment, FileSystemLoader

from scripts.digest_render import _sort_papers
from scripts.llm_classify import classify_paper
from scripts.rhinology_notes import add_notes
from scripts.rhinology_search import build_query, fetch_records, identifiers, load_config, recent_ids

LOGGER = logging.getLogger(__name__)

# "sinus" だけでは静脈洞・耳瘻孔、"ESS" だけでは眠気尺度も拾う。
# 薬剤の経鼻投与や鼻カニュラ、鼻咽腔疾患も、それだけでは対象外。
_TITLE = re.compile(
    r"""\b(?:
        rhinosinusitis|sinusitis|rhino-orbital|rhinit(?:is|ides)|rhinoconjunctivitis|
        rhinol(?:ogy|ogic(?:al)?)|sino[ -]?nasal|paranasal|endonasal|
        crs(?:wo?|s)np|ecrs|snot[ -]?(?:20|22)|fess|
        (?:frontal|maxillary|ethmoid(?:al)?|sphenoid(?:al)?)\s+sinus(?:es)?|
        sinus\s+(?:surger(?:y|ies)|ostia|implants?|irrigation|opacification|ostium)|
        rhinoseptoplasty|(?:septo)?rhinoplast(?:y|ies)|septoplast(?:y|ies)|turbin(?:ates?|oplasty)|
        ethmoiditis|ethmoidectomy|sphenoidotomy|antrostomy|epistaxis|nosebleeds?|
        rhinorrho?ea|rhinomanometry|choanal|olfactory[ -](?:dysfunction|disorders?|loss|function|impairment|training|testing|deficit\w*|recovery|epithelium|cleft|neuroblastoma)|(?:an|hy|par|phant)osmia|
        (?:sense|loss)\s+of\s+smell|smell\s+(?:loss|dysfunction|disorders?|training)|
        nasal[ -](?:polyps?|polyposis|obstruction|congestion|airways?|valves?|sept\w*|
          endoscop\w*|irrigations?|lavage|sprays?|secretions?|rins\w*|cavit\w*|mucos\w*|epitheli\w*|
          microbi\w*|transcriptom\w*|eosinophil\w*|surger\w*|reconstruction|fractures?|bone|deformit\w*|tip|ala|
          packing|symptoms?|patency|breathing|disease\w*|inflammation|tumou?rs?|cancer)
    )\b""",
    re.I | re.X,
)
_SUMMARY = re.compile(
    r"副鼻腔|鼻茸|鼻ポリープ|鼻炎|鼻出血|鼻中隔|鼻甲介|鼻弁|鼻閉|鼻腔腫瘍|"
    r"鼻形成|鼻翼|外鼻|鼻粘膜|上顎洞|前頭洞|篩骨洞|蝶形骨洞|嗅覚|嗅裂|CRS(?:wo?|s)NP",
    re.I,
)


def is_rhinology(paper: dict) -> bool:
    c = paper.get("classification") or {}
    if c.get("category") == "rhinology" or _TITLE.search(paper.get("title", "")):
        return True
    # 背景・併存症に一度触れただけのものや「ENTで重要な理由」のみの一致は除外。
    summary = c.get("japanese_summary_3lines") or []
    return sum(bool(_SUMMARY.search(line)) for line in summary if line) >= 2


# A single mention of rhinitis in another disease's abstract is rarely the subject.
_CORE = re.compile(
    r"\b(?:rhinosinusitis|sinusitis|crs(?:wo?|s)np|sinonasal|rhinitis|nasal polyps?|"
    r"endoscopic sinus surgery|epistaxis|olfactory dysfunction|nasal obstruction|septoplasty)\b", re.I,
)
_OMIT = re.compile(
    r"^(?:comment on|reply to|response to|in response to|corrigendum|erratum)\b|"
    r"\b(?:vomeronasal|bovine|porcine|drosophila|insects?|carp|zebrafish|canine|"
    r"nasal mucosal vaccine|paleopathology)\b", re.I,
)
_TOPICS = [
    ("腫瘍・病理", r"IP-SCC|carcinoma|neoplasm|papilloma|malignan|cancer|tumou?r|sarcoma|melanoma|neuroblastoma"),
    ("嗅覚", r"olfact|osmia|smell"),
    ("鼻出血", r"epistaxis|nosebleed|cauterization"),
    ("手術・鼻閉", r"sinus surgery|FESS|septoplast|rhinoplast|turbinat|nasal (?:surgery|airways?|obstruction|valve|septum)|endonasal"),
    ("鼻炎・アレルギー", r"rhinitis|rhinoconjunctivitis|rhinorrh"),
    ("副鼻腔炎・鼻茸", r"sinusitis|CRS(?:wo?|s)NP|nasal polyp|sinonasal|ecrs"),
]


def topic(paper: dict) -> str:
    if not _TITLE.search(paper["title"]):
        return "抄録で見つけた関連候補"
    for name, pattern in _TOPICS:
        if re.search(pattern, paper["title"], re.I):
            return name
    return "その他の鼻科研究"


def relevant(paper: dict) -> bool:
    title = paper["title"]
    if _OMIT.search(title) or _OMIT.search(paper.get("journal", "")):
        return False
    if set(paper.get("publication_types", [])) & {"Editorial", "Letter", "Comment", "News"}:
        return False
    return is_rhinology(paper) or len(_CORE.findall(paper.get("abstract", ""))) >= 3


def priority(paper: dict) -> int:
    """Prioritize clinical evidence, then practice and surgical research."""
    t = paper["title"]
    if not _TITLE.search(t):
        return 0
    types = set(paper.get("publication_types", []))
    if types & {"Practice Guideline", "Guideline", "Randomized Controlled Trial",
                "Meta-Analysis", "Systematic Review", "Clinical Trial, Phase III"} or re.search(
            r"meta-analysis|systematic review|randomi[sz]ed|guideline|expert consensus", t, re.I):
        return 3
    if types & {"Clinical Trial", "Multicenter Study", "Comparative Study"} or re.search(
            r"prospective|multicent|cohort|surgical outcomes|skill assessment|clinical trial|"
            r"treatment outcomes|recurrence|dupilumab|mepolizumab", t, re.I):
        return 2
    return 0 if "Case Reports" in types else 1


def combine(papers: list[dict], records: list[dict], previous: set[str]):
    """Prefer the existing summary when both searches find the same article."""
    matches = [p for p in records if relevant(p)]
    discovered = {k for p in matches for k in identifiers(p)}
    seen = previous.copy()
    shared, additions = [], []
    for p in papers:
        keys = identifiers(p)
        if not keys.intersection(seen) and (is_rhinology(p) or keys.intersection(discovered)):
            shared.append({**p, "origin": "全領域版"})
            seen.update(keys)
    for p in matches:
        keys = identifiers(p)
        if not keys.intersection(seen):
            additions.append({**p, "origin": "鼻科独自検索", "topic": topic(p)})
            seen.update(keys)
    return shared, sorted(additions, key=priority, reverse=True)


def summarize_new(papers: list[dict], limit: int) -> None:
    # Limit paid inference, never hide other relevant titles if the quota is exhausted.
    eligible = [p for p in papers if p.get("abstract") and priority(p) > 0]
    for paper in eligible[:limit]:
        try:
            paper["classification"] = classify_paper(paper)
        except Exception as exc:
            LOGGER.warning("Rhinology summaries interrupted (%s); retaining article links", type(exc).__name__)
            break


def publish_rhinology(
    papers: list[dict], digest_path: Path, digest_url: str, docs_dir: str | Path = "docs"
) -> tuple[str, int, int | None]:
    issue = date.fromisoformat(digest_path.stem.removeprefix("digest_"))
    docs = Path(docs_dir)
    docs.mkdir(parents=True, exist_ok=True)
    stats = None
    prior = recent_ids(docs, issue)
    try:
        config = load_config()
        query = build_query(config, issue)
        records, hits = fetch_records(query, config["max_results"])
        shared, additions = combine(papers, records, prior)
        summarize_new(additions, config["max_new_summaries"])
        stats = dict(
            hits=hits, retrieved=len(records),
            start=issue - timedelta(days=config["lookback_days"] - 1),
            url="https://pubmed.ncbi.nlm.nih.gov/?" + urlencode({"term": query}),
        )
    except Exception:
        LOGGER.exception("Independent query failed; using general digest only")
        shared, additions = combine(papers, [], prior)

    try:
        add_notes(additions)
    except Exception:
        LOGGER.exception("Short notes unavailable; preserving PubMed links and full summaries")
    total = render_issue(docs, issue, len(papers), shared, additions, stats)
    return urljoin(digest_url, f"rhinology.html?week={issue}"), total, len(additions) if stats else None


def render_issue(docs: Path, issue: date, general: int, shared: list[dict],
                 additions: list[dict], stats: dict | None) -> int:
    previous = sorted(
        (p.stem.removeprefix("rhinology_") for p in docs.glob("rhinology_????-??-??.html")
         if p.name < f"rhinology_{issue}.html"), reverse=True
    )[:4]
    featured = list(shared)
    groups = defaultdict(list)
    for paper in additions:
        c = paper.get("classification") or {}
        if any(c.get("japanese_summary_3lines") or []):
            featured.append(paper)
        else:
            groups[paper["topic"]].append(paper)
    total = len(shared) + len(additions)
    LOGGER.info("Rhinology: shared=%d additional=%d total=%d", len(shared), len(additions), total)
    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates"),
        autoescape=True, trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True,
    )
    page = env.get_template("rhinology.html").render(
        issue=issue, papers=_sort_papers(featured), total=total, previous=previous,
        shared=len(shared), extra=len(additions), stats=stats, groups=groups, general=general,
    )
    (docs / f"rhinology_{issue}.html").write_text(page, encoding="utf-8")
    index = env.get_template("rhinology_index.html").render(issue=issue)
    (docs / "rhinology.html").write_text(index, encoding="utf-8")
    return total
