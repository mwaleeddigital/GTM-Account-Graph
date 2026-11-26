"""Bulk insert without a dataframe library: rows go through a newline-delimited JSON file, which DuckDB reads in one pass
(executemany is a round trip per row)."""

from __future__ import annotations

import json
import os
import tempfile

import duckdb


def insert(con: duckdb.DuckDBPyConnection, table: str, rows: list[tuple]) -> None:
    if not rows:
        return
    cols = con.execute(f"describe {table}").fetchall()
    names, types = [c[0] for c in cols], [c[1] for c in cols]
    fd, path = tempfile.mkstemp(suffix=".ndjson")
    try:
        with os.fdopen(fd, "w") as fh:
            for r in rows:
                fh.write(json.dumps(dict(zip(names, r)), default=str) + "\n")
        spec = "{" + ", ".join(f"'{n}': '{t}'" for n, t in zip(names, types)) + "}"
        con.execute(f"insert into {table} select {', '.join(names)} from read_json('{path}', format = 'newline_delimited', columns = {spec})")
    finally:
        os.unlink(path)
