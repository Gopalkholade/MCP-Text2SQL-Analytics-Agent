import json
import yaml
from pathlib import Path
from typing import Dict, List, Any, Optional
import hashlib


class SchemaIndexer:
    """RAG Schema-Linker that indexes catalog DDL, column descriptions, 
    and semantic glossary terms for dense retrieval."""
    
    def __init__(self, embedding_model: str = "all-MiniLM-L6-v2"):
        self.embedding_model = embedding_model
        self.schema_index: Dict[str, List[Dict[str, Any]]] = {}
        self.metrics_index: Dict[str, Dict[str, Any]] = {}
        self._initialized = False
    
    def initialize(self, db_path: str = "data/warehouse.duckdb", 
                   metrics_path: str = "config/semantic_metrics.yaml"):
        """Load schema from DuckDB warehouse and metrics from YAML config."""
        # Load warehouse schema
        import duckdb
        con = duckdb.connect(db_path, read_only=True)
        tables = con.execute("SHOW TABLES").fetchall()
        
        for (tbl,) in tables:
            ddl = con.execute(f"DESCRIBE {tbl}").fetchall()
            columns = []
            for c in ddl:
                columns.append({
                    "name": c[0],
                    "type": c[1],
                    "null": c[2],
                    "table": tbl
                })
            self.schema_index[tbl] = columns
        
        con.close()
        
        # Load semantic metrics
        if Path(metrics_path).exists():
            with open(metrics_path, "r") as f:
                config = yaml.safe_load(f)
            for metric in config.get("metrics", []):
                self.metrics_index[metric["name"]] = metric
        
        self._initialized = True
    
    def retrieve_schema_context(self, query: str, k: int = 5) -> str:
        """Retrieve top-k relevant schema context for a natural language query.
        
        In a production system, this would use vector similarity search
        (FAISS/Chroma). For now, we return a text summary of relevant tables.
        """
        if not self._initialized:
            self.initialize()
        
        # Simple keyword-based relevance matching
        query_lower = query.lower()
        relevant_tables = []
        relevant_columns = []
        
        for table_name, columns in self.schema_index.items():
            # Check if table name or column names match query keywords
            table_score = sum(1 for kw in query_lower.split() if kw in table_name.lower())
            if table_score > 0:
                relevant_tables.append(table_name)
                for col in columns:
                    col_score = sum(1 for kw in query_lower.split() if kw in col["name"].lower())
                    if col_score > 0:
                        relevant_columns.append({
                            "table": table_name,
                            "name": col["name"],
                            "type": col["type"]
                        })
        
        # Also check metric definitions
        metric_descriptions = []
        for name,_def in self.metrics_index.items():
            score = sum(1 for kw in query_lower.split() if kw in name.lower() or kw in _def.get("description", "").lower())
            if score > 0:
                metric_descriptions.append({
                    "name": name,
                    "description": _def.get("description", ""),
                    "sql_formula": _def.get("sql_formula", "")
                })
        
        context_parts = []
        
        if relevant_tables:
            tables_str = ", ".join(relevant_tables)
            context_parts.append(f"Relevant tables: {tables_str}")
        
        if relevant_columns:
            cols_str = "; ".join([f"{c['table']}.{c['name']}" for c in relevant_columns[:10]])
            context_parts.append(f"Relevant columns: {cols_str}")
        
        if metric_descriptions:
            metrics_str = "; ".join([f"{m['name']}: {m['sql_formula']}" for m in metric_descriptions[:5]])
            context_parts.append(f"Semantic metrics: {metrics_str}")
        
        return " | ".join(context_parts) if context_parts else "No specific schema context found."
    
    def retrieve_metric_definition(self, metric_name: str) -> Optional[Dict[str, Any]]:
        """Retrieve a specific metric definition by name."""
        return self.metrics_index.get(metric_name)


# Global instance for the agent to use
schema_indexer = SchemaIndexer()


def retrieve_schema_for_query(query: str, k: int = 5) -> str:
    """Convenience function to retrieve schema context for a query."""
    return schema_indexer.retrieve_schema_context(query, k=k)


def get_metric(metric_name: str) -> Optional[Dict[str, Any]]:
    """Convenience function to get a metric definition."""
    return schema_indexer.retrieve_metric_definition(metric_name)