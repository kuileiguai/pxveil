"""A small local knowledge base: upload text, retrieve the relevant passages.

No vector database. Chinese text has no spaces, so retrieval uses character
bigrams plus keyword hits, scored with IDF. For a few hundred documents this
beats an embedding call: no network, no key, instant, and easy to explain when
an answer looks wrong.
"""

from __future__ import annotations

import math
import re
import time
import uuid
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

CHUNK_CHARS = 420
OVERLAP = 60
MAX_CHUNKS = 4000

# Retrieval cannot know that "多少钱" and "价格" mean the same thing; a small
# synonym table closes the gap that matters most in practice.
SYNONYMS = {
    "多少钱": ["价格", "费用", "收费", "月费", "价钱", "资费", "元"],
    "价格": ["多少钱", "费用", "月费", "价钱", "收费"],
    "费用": ["价格", "多少钱", "收费", "月费"],
    "退款": ["退货", "退费", "退钱"],
    "客服": ["人工", "联系", "售后"],
    "怎么": ["如何", "怎样"],
    "介绍": ["说明", "简介", "是什么"],
    "多久": ["时间", "时长", "几天"],
    "在哪": ["位置", "地址", "地点"],
}

_SPLIT = re.compile(r"(?<=[。！？!?；;\n])")
_CLEAN = re.compile(r"[^\w\u4e00-\u9fff]+")


def _bigrams(text: str) -> list[tuple[str, float]]:
    """Character bigrams: the workhorse for Chinese without a segmenter."""
    cleaned = _CLEAN.sub("", text.lower())
    if not cleaned:
        return []
    grams: list[tuple[str, float]] = [(cleaned[i : i + 2], 1.0) for i in range(len(cleaned) - 1)]
    # A query like "多少钱" shares no bigram with "每月九十九元", so single
    # characters carry real signal too — at a quarter of the weight, so they
    # break ties without dragging in noise.
    grams.extend((char, 0.25) for char in cleaned)
    # Latin words also matter, so keep any run of ascii letters as a token.
    grams.extend((word, 1.0) for word in re.findall(r"[a-z0-9]{2,}", text.lower()))
    return grams


@dataclass
class Chunk:
    id: str
    doc_id: str
    title: str
    text: str
    index: int
    grams: Counter = field(default_factory=Counter)


@dataclass
class Document:
    id: str
    title: str
    text: str
    created_at: float
    chunks: int
    source: str = "text"


class KnowledgeBase:
    """Documents plus an inverted index, rebuilt whenever the corpus changes."""

    def __init__(self) -> None:
        self.documents: dict[str, Document] = {}
        self._chunks: list[Chunk] = []
        self._df: Counter = Counter()
        self._dirty = True

    # ---- writes ----

    def add(self, title: str, text_value: str, source: str = "text") -> Document:
        text_value = (text_value or "").strip()
        if not text_value:
            raise ValueError("内容为空")
        doc_id = "doc-" + uuid.uuid4().hex[:8]
        pieces = self._split(text_value)
        document = Document(
            id=doc_id,
            title=(title or "未命名资料").strip(),
            text=text_value,
            created_at=time.time(),
            chunks=len(pieces),
            source=source,
        )
        self.documents[doc_id] = document
        for index, piece in enumerate(pieces):
            self._chunks.append(
                Chunk(
                    id=f"{doc_id}#{index}",
                    doc_id=doc_id,
                    title=document.title,
                    text=piece,
                    index=index,
                    grams=Counter(dict(_bigrams(piece))),
                )
            )
        self._dirty = True
        return document

    def remove(self, doc_id: str) -> bool:
        if doc_id not in self.documents:
            return False
        del self.documents[doc_id]
        self._chunks = [chunk for chunk in self._chunks if chunk.doc_id != doc_id]
        self._dirty = True
        return True

    def clear(self) -> int:
        count = len(self.documents)
        self.documents.clear()
        self._chunks.clear()
        self._dirty = True
        return count

    # ---- reads ----

    def _split(self, text_value: str) -> list[str]:
        """Sentence-aware chunks: a chunk should not cut a sentence in half."""
        sentences = [part for part in _SPLIT.split(text_value) if part.strip()]
        chunks: list[str] = []
        buffer = ""
        for sentence in sentences:
            if len(buffer) + len(sentence) > CHUNK_CHARS and buffer:
                chunks.append(buffer.strip())
                buffer = buffer[-OVERLAP:] if OVERLAP else ""
            buffer += sentence
        if buffer.strip():
            chunks.append(buffer.strip())
        return chunks[:MAX_CHUNKS] or [text_value[:CHUNK_CHARS]]

    def _index(self) -> None:
        if not self._dirty:
            return
        self._df = Counter()
        for chunk in self._chunks:
            for gram in chunk.grams:
                self._df[gram] += 1
        self._dirty = False

    def search(self, query: str, limit: int = 3, min_score: float = 0.08) -> list[dict[str, Any]]:
        self._index()
        if not self._chunks or not query.strip():
            return []
        total = len(self._chunks)
        expanded = query
        for word, alternatives in SYNONYMS.items():
            if word in query:
                expanded += " " + " ".join(alternatives)
        query_grams: Counter = Counter()
        strong: set[str] = set()
        for gram, weight in _bigrams(expanded):
            query_grams[gram] += weight
            if weight >= 1.0:
                strong.add(gram)
        if not query_grams:
            return []
        scored: list[tuple[float, Chunk]] = []
        for chunk in self._chunks:
            # Single characters alone are too weak to justify a hit: a query must
            # share at least one real word (bigram) with the passage, or
            # "今天天气" would match "今天可以退款".
            if strong and not (strong & set(chunk.grams)):
                continue
            score = 0.0
            for gram, weight in query_grams.items():
                if gram not in chunk.grams:
                    continue
                idf = math.log((total + 1) / (self._df[gram] + 0.5))
                score += weight * max(0.0, idf) * (1 + math.log(1 + chunk.grams[gram]))
            if score > 0:
                # Long chunks should not win just by being long.
                scored.append((score / math.sqrt(len(chunk.text) + 1), chunk))
        scored.sort(key=lambda item: item[0], reverse=True)
        if not scored:
            return []
        best = scored[0][0]
        out = []
        for score, chunk in scored[:limit]:
            if best and score / best < min_score:
                continue
            out.append(
                {
                    "chunkId": chunk.id,
                    "docId": chunk.doc_id,
                    "title": chunk.title,
                    "text": chunk.text,
                    "score": round(score / best, 3) if best else 0.0,
                }
            )
        return out

    def context(self, query: str, limit: int = 3) -> str:
        """Prompt-ready passages, or an empty string when nothing matches."""
        hits = self.search(query, limit=limit)
        if not hits:
            return ""
        lines = []
        for hit in hits:
            lines.append(f"【{hit['title']}】{hit['text']}")
        return "\n\n".join(lines)

    def stats(self) -> dict[str, Any]:
        return {
            "documents": len(self.documents),
            "chunks": len(self._chunks),
            "chars": sum(len(doc.text) for doc in self.documents.values()),
        }
