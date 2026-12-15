"""Hybrid retrieval: BM25 + vectors, merged with reciprocal rank fusion, then a cross-encoder re-ranker."""
import re
import threading
from dataclasses import dataclass

from qdrant_client import QdrantClient, models
from rank_bm25 import BM25Okapi
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import codes as fault_codes
from .config import get_settings
from .db import Chunk, LogEntry

MODES = ("bm25", "vector", "hybrid", "hybrid_rerank")
CANDIDATES = 30
RERANK_TOP = 24
# An exact code match is pinned to the top only if the re-ranker does not clearly reject it:
# "F0001" also matches "Code: 01" in a Modbus table, which the re-ranker scores near -11.
EXACT_FLOOR = -5.0


def tokenize(text: str) -> list[str]:
    tokens = []
    for word in re.findall(r"[a-z0-9]+(?:-[a-z0-9]+)*", text.lower()):
        if "-" in word:  # "over-current" matches "overcurrent", "over" and "current"
            tokens.append(word.replace("-", ""))
            tokens.extend(word.split("-"))
        else:
            tokens.append(word)
            if re.fullmatch(r"[a-z]*0+\d+", word):
                tokens.append(fault_codes.norm(word))
    return tokens


# Without the memory arena ONNX Runtime returns memory after each batch (8 GB laptops, small servers).
LOW_MEMORY = {"enable_cpu_mem_arena": False}


class FastEmbedder:
    dim = 384

    def __init__(self):
        from fastembed import TextEmbedding
        s = get_settings()
        self.model = TextEmbedding(s.embed_model, cache_dir=str(s.data_dir / "models"),
                                   extra_session_options=LOW_MEMORY)

    def documents(self, texts):
        return [v.tolist() for v in self.model.embed(texts, batch_size=4)]

    def query(self, text):
        return next(iter(self.model.query_embed(text))).tolist()


class FastReranker:
    def __init__(self):
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        s = get_settings()
        self.model = TextCrossEncoder(s.rerank_model, cache_dir=str(s.data_dir / "models"),
                                      extra_session_options=LOW_MEMORY)

    def scores(self, query, texts):
        return list(self.model.rerank(query, texts, batch_size=4))


@dataclass
class Hit:
    id: int
    score: float
    exact_code: bool = False


class Retriever:
    def __init__(self, client: QdrantClient | None = None, embedder=None, reranker=None):
        s = get_settings()
        if client is None:
            client = (QdrantClient(url=s.qdrant_url, api_key=s.qdrant_api_key or None) if s.qdrant_url
                      else QdrantClient(path=str(s.data_dir / "qdrant")))
        self.client = client
        self._embedder = embedder
        self._reranker = reranker
        self._lock = threading.RLock()  # embedded Qdrant and the models are not thread safe
        self._bm25: dict = {}
        self._ready: set[str] = set()

    @property
    def embedder(self):
        if self._embedder is None:
            self._embedder = FastEmbedder()
        return self._embedder

    @property
    def reranker(self):
        if self._reranker is None:
            self._reranker = FastReranker()
        return self._reranker

    def _collection(self, name: str) -> str:
        if name not in self._ready:
            if not self.client.collection_exists(name):
                self.client.create_collection(name, vectors_config=models.VectorParams(
                    size=self.embedder.dim, distance=models.Distance.COSINE))
            self._ready.add(name)
        return name

    def _upsert(self, collection: str, items: list[tuple[int, int, str]], extra: dict | None = None, progress=None):
        """items: (id, machine_id, text)"""
        for start in range(0, len(items), 64):
            batch = items[start:start + 64]
            with self._lock:
                vectors = self.embedder.documents([text for _, _, text in batch])
                self.client.upsert(self._collection(collection), points=[
                    models.PointStruct(id=i, vector=v, payload={"machine_id": m, **(extra or {})})
                    for (i, m, _), v in zip(batch, vectors)])
            if progress:
                progress(start + len(batch), len(items))

    def index_chunks(self, chunks: list[Chunk], progress=None):
        items = [(c.id, c.machine_id, f"{c.section}\n{c.text}") for c in chunks]
        if chunks:
            self._upsert("chunks", items, {"manual_id": chunks[0].manual_id}, progress)
        self._bm25.clear()

    def index_logs(self, logs: list[LogEntry]):
        self._upsert("logs", [(l.id, l.machine_id, log_text(l)) for l in logs])

    def delete_manual(self, manual_id: int):
        with self._lock:
            self.client.delete(self._collection("chunks"), points_selector=models.FilterSelector(filter=models.Filter(
                must=[models.FieldCondition(key="manual_id", match=models.MatchValue(value=manual_id))])))
        self._bm25.clear()

    def delete_log(self, log_id: int):
        with self._lock:
            self.client.delete(self._collection("logs"), points_selector=models.PointIdsList(points=[log_id]))

    def _vector(self, collection: str, query: str, machine_ids: list[int] | None, limit: int) -> list[tuple[int, float]]:
        flt = None
        if machine_ids is not None:
            flt = models.Filter(must=[models.FieldCondition(key="machine_id", match=models.MatchAny(any=machine_ids))])
        with self._lock:
            result = self.client.query_points(self._collection(collection), query=self.embedder.query(query),
                                              query_filter=flt, limit=limit)
        return [(p.id, p.score) for p in result.points]

    def _corpus(self, db: Session, machine_ids: list[int] | None):
        where = [] if machine_ids is None else [Chunk.machine_id.in_(machine_ids)]
        stamp = db.execute(select(func.count(Chunk.id), func.max(Chunk.id)).where(*where)).one()
        key = None if machine_ids is None else tuple(sorted(machine_ids))
        cached = self._bm25.get(key)
        if cached and cached[0] == tuple(stamp):
            return cached[1]
        rows = db.execute(select(Chunk.id, Chunk.section, Chunk.text, Chunk.codes, Chunk.kind).where(*where)).all()
        corpus = None
        if rows:
            ids = [r.id for r in rows]
            bm25 = BM25Okapi([tokenize(f"{r.section} {r.codes} {r.text}") for r in rows])
            code_index: dict[str, list[int]] = {}
            for r in rows:
                if r.kind == "fault":
                    for code in r.codes.split():
                        code_index.setdefault(fault_codes.norm(code), []).append(r.id)
            corpus = (ids, bm25, code_index)
        self._bm25[key] = (tuple(stamp), corpus)
        return corpus

    def search(self, db: Session, query: str, machine_ids: list[int] | None = None, k: int = 6,
               mode: str = "hybrid_rerank") -> list[Hit]:
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode}")
        if machine_ids == []:
            return []
        corpus = self._corpus(db, machine_ids)
        if corpus is None:
            return []
        ids, bm25, code_index = corpus
        expanded = fault_codes.expand(query)

        lexical: list[int] = []
        if mode != "vector":
            scores = bm25.get_scores(tokenize(expanded))
            order = sorted(range(len(ids)), key=lambda i: scores[i], reverse=True)[:CANDIDATES]
            lexical = [ids[i] for i in order if scores[i] > 0]
        if mode == "bm25":
            return [Hit(i, 1 / (n + 1)) for n, i in enumerate(lexical[:k])]
        semantic = [i for i, _ in self._vector("chunks", expanded, machine_ids, CANDIDATES)]
        if mode == "vector":
            return [Hit(i, 1 / (n + 1)) for n, i in enumerate(semantic[:k])]

        fused: dict[int, float] = {}
        for ranking in (lexical, semantic):
            for rank, i in enumerate(ranking):
                fused[i] = fused.get(i, 0) + 1 / (60 + rank)
        ordered = sorted(fused, key=fused.get, reverse=True)
        if mode == "hybrid":
            return [Hit(i, fused[i]) for i in ordered[:k]]

        # Fault rows that match a code in the question are always considered.
        exact = [i for code in sorted(fault_codes.match(query, set(code_index))) for i in code_index[code]][:12]
        pool = list(dict.fromkeys(exact + ordered[:RERANK_TOP]))
        rows = {c.id: c for c in db.scalars(select(Chunk).where(Chunk.id.in_(pool)))}
        pool = [i for i in pool if i in rows]
        with self._lock:
            scores = self.reranker.scores(expanded, [f"{rows[i].section}\n{rows[i].text}"[:1600] for i in pool])
        pinned = {i for i, score in zip(pool, scores) if i in set(exact) and score > EXACT_FLOOR}
        ranked = sorted(zip(pool, scores), key=lambda p: (p[0] in pinned, p[1]), reverse=True)
        return [Hit(i, float(score), i in pinned) for i, score in ranked[:k]]

    def search_logs(self, db: Session, query: str, machine_ids: list[int] | None, k: int = 3) -> list[LogEntry]:
        """Past fixes similar to the question, from entries that were not rejected."""
        stmt = select(LogEntry).where(LogEntry.status != "rejected")
        if machine_ids is not None:
            stmt = stmt.where(LogEntry.machine_id.in_(machine_ids))
        logs = {l.id: l for l in db.scalars(stmt)}
        if not logs:
            return []
        wanted = fault_codes.match(query, {fault_codes.norm(l.fault_code) for l in logs.values() if l.fault_code})
        expanded = fault_codes.expand(query)
        pool = [i for i, score in self._vector("logs", expanded, machine_ids, 20) if i in logs and score > 0.55]
        pool += [i for i, l in logs.items() if fault_codes.norm(l.fault_code) in wanted and i not in pool][:20]
        if not pool:
            return []
        with self._lock:
            scores = self.reranker.scores(expanded, [log_text(logs[i]) for i in pool])

        def key(pair):
            entry = logs[pair[0]]
            return (fault_codes.norm(entry.fault_code) in wanted, entry.status == "approved", pair[1])

        ranked = sorted(zip(pool, scores), key=key, reverse=True)
        # Without a matching code, only clearly related entries are worth showing.
        keep = [i for i, score in ranked if fault_codes.norm(logs[i].fault_code) in wanted or (not wanted and score > -4)]
        return [logs[i] for i in keep[:k]]


def log_text(entry: LogEntry) -> str:
    return f"Fault {entry.fault_code}. Symptom: {entry.symptom} Fix: {entry.action}"
