"""RAG Schema-Linker indexing catalog DDLs, descriptions, FKs, sample values, and metrics.

Uses Chroma + SentenceTransformers (``all-MiniLM-L6-v2``) when installed and enabled;
otherwise falls back to a deterministic pure-Python TF-IDF cosine similarity index so
the project runs reliably in minimal and offline environments.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import yaml

from src.mcp_server.db import get_read_only_connection, get_schema_metadata

_TOKEN_RE = re.compile(r"[a-z0-9_]+")
_STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "for", "to", "by", "and", "or",
    "is", "are", "was", "were", "with", "from", "as", "at", "be", "show",
    "list", "find", "get", "me", "give", "what", "which", "who", "all",
    "how", "many", "much", "their", "have", "has", "not", "no",
}


def _tokenize(text: str) -> List[str]:
    return [tok for tok in _TOKEN_RE.findall(text.lower()) if tok not in _STOPWORDS and len(tok) > 1]


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


class SchemaIndexer:
    """Indexes warehouse schema metadata and semantic metrics for top-k retrieval."""

    def __init__(
        self,
        embedding_model: str = "all-MiniLM-L6-v2",
        vector_store: str = "auto",
        persist_dir: Optional[str] = None,
    ) -> None:
        self.embedding_model = embedding_model
        self.vector_store = vector_store
        self.persist_dir = persist_dir
        self.schema_index: Dict[str, Dict[str, Any]] = {}
        self.metrics_index: Dict[str, Dict[str, Any]] = {}
        self.documents: List[Dict[str, Any]] = []
        self._tfidf_vectors: List[Dict[str, float]] = []
        self._idf: Dict[str, float] = {}
        self._chroma_collection: Any = None
        self._initialized = False

    def initialize(
        self,
        db_path: Optional[str] = None,
        metrics_path: str = "config/semantic_metrics.yaml",
        include_samples: bool = True,
    ) -> None:
        """Load warehouse schema, sample values, and semantic metrics into the index."""
        self.schema_index.clear()
        self.metrics_index.clear()
        self.documents.clear()

        schema_meta = get_schema_metadata(db_path=db_path)
        samples_map: Dict[str, Dict[str, List[str]]] = {}
        if include_samples:
            samples_map = self._fetch_sample_values([t["table"] for t in schema_meta], db_path=db_path)

        for tbl_info in schema_meta:
            tbl = tbl_info["table"]
            self.schema_index[tbl] = tbl_info
            col_lines = []
            for col in tbl_info.get("columns", []):
                sample_vals = samples_map.get(tbl, {}).get(col["name"], [])
                sample_str = f" [samples: {', '.join(sample_vals)}]" if sample_vals else ""
                desc_str = f" - {col['description']}" if col.get("description") else ""
                col_lines.append(f"  - {col['name']} ({col['type']}){desc_str}{sample_str}")

            fk_lines = [
                f"  FK: {fk['column']} -> {fk['references_table']}.{fk['references_column']}"
                for fk in tbl_info.get("foreign_keys", [])
            ]
            doc_text = "\n".join(
                [
                    f"TABLE {tbl}: {tbl_info.get('description', '')}",
                    "Columns:",
                    *col_lines,
                    *(["Foreign Keys:", *fk_lines] if fk_lines else []),
                ]
            )
            self.documents.append(
                {
                    "id": f"table:{tbl}",
                    "kind": "table",
                    "name": tbl,
                    "text": doc_text,
                    "tokens": _tokenize(f"{tbl} {tbl.replace('_', ' ')} {doc_text}"),
                }
            )

        mpath = Path(metrics_path)
        if mpath.exists():
            config = yaml.safe_load(mpath.read_text(encoding="utf-8")) or {}
            for metric in config.get("metrics", []):
                name = metric["name"]
                self.metrics_index[name] = metric
                aliases = ", ".join(metric.get("aliases", []))
                tables = ", ".join(metric.get("tables", []))
                filters = ", ".join(metric.get("filters", []))
                dims = ", ".join(metric.get("dimensions", []))
                doc_text = (
                    f"METRIC {name} (aliases: {aliases}): {metric.get('description', '')}\n"
                    f"  Formula: {metric.get('sql_formula', '')}\n"
                    f"  Tables: {tables}\n"
                    f"  Filters: {filters or 'none'}\n"
                    f"  Dimensions: {dims}"
                )
                self.documents.append(
                    {
                        "id": f"metric:{name}",
                        "kind": "metric",
                        "name": name,
                        "text": doc_text,
                        "tokens": _tokenize(f"{name.replace('_', ' ')} {aliases} {doc_text}"),
                    }
                )

        if self.vector_store in ("chroma", "auto"):
            self._try_init_chroma()
        self._build_tfidf_index()
        self._initialized = True

    def _fetch_sample_values(
        self, tables: List[str], db_path: Optional[str] = None, limit: int = 4
    ) -> Dict[str, Dict[str, List[str]]]:
        samples: Dict[str, Dict[str, List[str]]] = {}
        try:
            with get_read_only_connection(db_path) as con:
                for tbl in tables:
                    samples[tbl] = {}
                    cols = con.execute(f'DESCRIBE "{tbl}"').fetchall()
                    for col_row in cols:
                        col_name, col_type = col_row[0], str(col_row[1]).upper()
                        if "CHAR" in col_type or "TEXT" in col_type:
                            vals = con.execute(
                                f'SELECT DISTINCT "{col_name}" FROM "{tbl}" '
                                f'WHERE "{col_name}" IS NOT NULL LIMIT {limit}'
                            ).fetchall()
                            samples[tbl][col_name] = [str(v[0]) for v in vals if len(str(v[0])) <= 40]
        except Exception:
            return {}
        return samples

    def _try_init_chroma(self) -> None:
        try:
            import chromadb
            from chromadb.utils import embedding_functions

            client = (
                chromadb.PersistentClient(path=self.persist_dir)
                if self.persist_dir
                else chromadb.Client()
            )
            ef = embedding_functions.SentenceTransformerEmbeddingFunction(
                model_name=self.embedding_model
            )
            collection = client.get_or_create_collection(
                name="schema_and_metrics", embedding_function=ef
            )
            if self.documents:
                collection.upsert(
                    ids=[d["id"] for d in self.documents],
                    documents=[d["text"] for d in self.documents],
                    metadatas=[{"kind": d["kind"], "name": d["name"]} for d in self.documents],
                )
            self._chroma_collection = collection
        except Exception:
            self._chroma_collection = None

    def _build_tfidf_index(self) -> None:
        n_docs = len(self.documents)
        if n_docs == 0:
            self._idf = {}
            self._tfidf_vectors = []
            return

        df: Counter[str] = Counter()
        for doc in self.documents:
            for term in set(doc["tokens"]):
                df[term] += 1

        self._idf = {term: math.log((1 + n_docs) / (1 + count)) + 1.0 for term, count in df.items()}
        vectors: List[Dict[str, float]] = []
        for doc in self.documents:
            counts = Counter(doc["tokens"])
            total = sum(counts.values()) or 1
            vec = {term: (count / total) * self._idf.get(term, 1.0) for term, count in counts.items()}
            norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
            vectors.append({k: v / norm for k, v in vec.items()})
        self._tfidf_vectors = vectors

    def _retrieve_ranked(self, query: str, k: int) -> List[Tuple[Dict[str, Any], float]]:
        if self._chroma_collection is not None:
            try:
                res = self._chroma_collection.query(query_texts=[query], n_results=min(k, len(self.documents)))
                ids = res.get("ids", [[]])[0]
                distances = res.get("distances", [[]])[0]
                by_id = {d["id"]: d for d in self.documents}
                return [
                    (by_id[doc_id], 1.0 / (1.0 + float(dist)))
                    for doc_id, dist in zip(ids, distances)
                    if doc_id in by_id
                ]
            except Exception:
                pass

        q_tokens = _tokenize(query)
        q_counts = Counter(q_tokens)
        q_total = sum(q_counts.values()) or 1
        q_vec = {term: (c / q_total) * self._idf.get(term, 0.5) for term, c in q_counts.items()}
        q_norm = math.sqrt(sum(v * v for v in q_vec.values())) or 1.0
        q_vec = {t: v / q_norm for t, v in q_vec.items()}

        scored: List[Tuple[Dict[str, Any], float]] = []
        for doc, doc_vec in zip(self.documents, self._tfidf_vectors):
            sim = sum(weight * doc_vec.get(term, 0.0) for term, weight in q_vec.items())
            # Small bonus for exact name/alias appearance
            if doc["name"].lower().replace("_", " ") in query.lower():
                sim += 0.35
            scored.append((doc, sim))

        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[: max(1, k)]

    def retrieve_schema_context(
        self,
        query: str,
        k: int = 5,
        max_tokens: int = 2500,
    ) -> str:
        """Retrieve top-k relevant tables and semantic metrics within a token budget."""
        if not self._initialized:
            self.initialize()

        ranked = self._retrieve_ranked(query, k=max(k * 2, len(self.documents)))
        selected_tables: List[Dict[str, Any]] = []
        selected_metrics: List[Dict[str, Any]] = []

        for doc, score in ranked:
            if doc["kind"] == "table" and len(selected_tables) < k:
                selected_tables.append(doc)
            elif doc["kind"] == "metric" and score > 0.05 and len(selected_metrics) < 3:
                selected_metrics.append(doc)

        # Ensure FK-referenced tables are included if a selected table points to them.
        included_names = {d["name"] for d in selected_tables}
        for doc in list(selected_tables):
            for fk in self.schema_index.get(doc["name"], {}).get("foreign_keys", []):
                ref = fk["references_table"]
                if ref not in included_names and len(selected_tables) < k:
                    ref_doc = next((d for d in self.documents if d["id"] == f"table:{ref}"), None)
                    if ref_doc:
                        selected_tables.append(ref_doc)
                        included_names.add(ref)

        chunks: List[str] = []
        used_tokens = 0
        for doc in [*selected_tables, *selected_metrics]:
            cost = _estimate_tokens(doc["text"])
            if chunks and used_tokens + cost > max_tokens:
                break
            chunks.append(doc["text"])
            used_tokens += cost

        return "\n\n".join(chunks) if chunks else "No schema context available."

    def retrieve_metric_definition(self, metric_name: str) -> Optional[Dict[str, Any]]:
        """Retrieve a specific semantic metric definition by canonical name."""
        if not self._initialized:
            self.initialize()
        return self.metrics_index.get(metric_name)


schema_indexer = SchemaIndexer(vector_store="auto")


def retrieve_schema_for_query(query: str, k: int = 5, max_tokens: int = 2500) -> str:
    """Convenience wrapper to retrieve top-k schema and metric context."""
    return schema_indexer.retrieve_schema_context(query, k=k, max_tokens=max_tokens)


def get_metric(metric_name: str) -> Optional[Dict[str, Any]]:
    """Convenience wrapper to get a metric definition."""
    return schema_indexer.retrieve_metric_definition(metric_name)
