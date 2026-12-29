"""鼻・副鼻腔版。全領域版と同じ論文・分類・要約を再利用する。"""
from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from urllib.parse import urljoin

from jinja2 import Environment, FileSystemLoader

from scripts.digest_render import _sort_papers

# "sinus" だけでは静脈洞・耳瘻孔、"ESS" だけでは眠気尺度も拾う。
# 薬剤の経鼻投与や鼻カニュラ、鼻咽腔疾患も、それだけでは対象外。
_TITLE = re.compile(
    r"""\b(?:
        rhinosinusitis|sinusitis|rhinit(?:is|ides)|rhinoconjunctivitis|
        rhinol(?:ogy|ogic(?:al)?)|sino[ -]?nasal|paranasal|endonasal|
        crs(?:wo?|s)np|ecrs|snot[ -]?(?:20|22)|fess|
        (?:frontal|maxillary|ethmoid(?:al)?|sphenoid(?:al)?)\s+sinus(?:es)?|
        sinus\s+(?:surger(?:y|ies)|ostia|implants?|irrigation|opacification|ostium)|
        (?:septo)?rhinoplast(?:y|ies)|septoplast(?:y|ies)|turbin(?:ates?|oplasty)|
        ethmoidectomy|sphenoidotomy|antrostomy|epistaxis|nosebleeds?|
        rhinorrho?ea|rhinomanometry|choanal|olfact(?:ion|ory)|(?:an|hy|par|phant)osmia|
        (?:sense|loss)\s+of\s+smell|smell\s+(?:loss|dysfunction|disorders?|training)|
        nasal[ -](?:polyps?|polyposis|obstruction|congestion|airway|valves?|sept\w*|
          endoscop\w*|irrigation|lavage|rins\w*|cavit\w*|mucos\w*|epitheli\w*|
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


def publish_rhinology(
    papers: list[dict], digest_path: Path, digest_url: str, docs_dir: str | Path = "docs"
) -> tuple[str, int]:
    issue = date.fromisoformat(digest_path.stem.removeprefix("digest_"))
    selected = _sort_papers([p for p in papers if is_rhinology(p)])
    docs = Path(docs_dir)
    docs.mkdir(parents=True, exist_ok=True)
    previous = sorted(
        (p.stem.removeprefix("rhinology_") for p in docs.glob("rhinology_????-??-??.html")
         if p.name < f"rhinology_{issue}.html"), reverse=True
    )[:4]
    env = Environment(
        loader=FileSystemLoader(Path(__file__).parent / "templates"),
        autoescape=True, trim_blocks=True, lstrip_blocks=True, keep_trailing_newline=True,
    )
    page = env.get_template("rhinology.html").render(
        issue=issue, papers=selected, total=len(papers), previous=previous,
    )
    (docs / f"rhinology_{issue}.html").write_text(page, encoding="utf-8")
    index = env.get_template("rhinology_index.html").render(issue=issue)
    (docs / "rhinology.html").write_text(index, encoding="utf-8")
    return urljoin(digest_url, f"rhinology.html?week={issue}"), len(selected)
