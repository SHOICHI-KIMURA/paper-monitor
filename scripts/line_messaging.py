from __future__ import annotations

import logging
import os

import requests

LOGGER = logging.getLogger(__name__)
LINE_BROADCAST_URL = "https://api.line.me/v2/bot/message/broadcast"


def notify_line(
    digest_url: str, papers: list[dict], *, rhinology: tuple[str, int, int | None] | None = None
) -> None:
    token = os.getenv("LINE_CHANNEL_TOKEN") or os.getenv("LINE_CHANNEL_ACCESS_TOKEN")
    if not token:
        raise RuntimeError("LINE_CHANNEL_TOKEN is not set")

    must_reads = [
        paper for paper in papers
        if (paper.get("classification") or {}).get("recommendation") == "必読"
    ][:3]
    lines = ["今週のPaper Digest", digest_url]
    if rhinology is not None:
        url, count, extra = rhinology
        source = f"独自検索で{extra}本追加" if extra is not None else "独自検索エラーのため全領域版からのみ"
        lines.extend(["", f"鼻・副鼻腔だけ読む（{count}本・{source}）", url])
        if must_reads:
            lines.extend(["", "全領域の必読論文"])
    notion_failures = sum(
        1 for paper in papers if paper.get("notion_status") == "failed"
    )
    if notion_failures:
        lines.append(f"⚠️ Notion保存失敗: {notion_failures}件（Digestは作成済み）")
    lines.extend(f"- {paper.get('title', '')}" for paper in must_reads)
    message = "\n".join(lines)

    response = requests.post(
        LINE_BROADCAST_URL,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        json={"messages": [{"type": "text", "text": message[:5000]}]},
        timeout=30,
    )
    response.raise_for_status()
    LOGGER.info("Sent LINE Messaging API broadcast")
