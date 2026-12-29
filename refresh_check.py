from pathlib import Path
from bs4 import BeautifulSoup
from scripts.rhinology import publish_rhinology, is_rhinology
from scripts.line_messaging import notify_line
from unittest.mock import patch
import os
url = 'https://shoichi-kimura.github.io/paper-monitor/index.html'
for page in [Path("docs/digest_2026-12-27.html")]:
    soup = BeautifulSoup(page.read_text(), 'html.parser')
    cards = soup.select('article')
    papers = []
    print(page.name,len(cards))
    for i, c in enumerate(cards):
        journal, impact, pub_date = c.select_one('.journal').find_all(string=True,recursive=False)[-1].strip().rsplit(' / ',2)
        summary, why = [[item.text.strip() for item in u.select('li')] for u in c.select("ul")]
        paper = dict(title=c.h2.text.strip(),url=c.a['href'], journal=journal,impact_factor=float(impact[3:]),pub_date=pub_date,
                     classification=dict(recommendation=c.select_one('.badge').text, japanese_summary_3lines=summary, why_important_for_ent=why))
        papers.append(paper)
        if is_rhinology(paper): print(i,paper['title'][:60])
    result = publish_rhinology(papers, page, url)
    print(result)
assert result[2] is not None and result[2] > 0
