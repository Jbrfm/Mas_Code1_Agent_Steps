"""MCP tools for facts that survive agent restarts."""

import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from mcp.server.fastmcp import FastMCP

mcp = FastMCP("memory")
MEMORY_FILE = Path("memory.sqlite3")


@contextmanager
def memory_db():
    with closing(sqlite3.connect(MEMORY_FILE)) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS facts (id INTEGER PRIMARY KEY, fact TEXT NOT NULL UNIQUE)"
        )
        yield db


@mcp.tool()
def remember(fact: str) -> str:
    """Save a lasting fact about the user or project for future conversations."""
    fact = fact.strip()
    if not fact:
        raise ValueError("Fact must contain text.")
    with memory_db() as db:
        db.execute("INSERT INTO facts (fact) VALUES (?) ON CONFLICT(fact) DO NOTHING", (fact,))
    return "Saved."


@mcp.tool()
def recall() -> str:
    """Read the saved user or project facts before answering a question about them."""
    with memory_db() as db:
        facts = [fact for (fact,) in db.execute("SELECT fact FROM facts ORDER BY id")]
    return json.dumps(facts, ensure_ascii=False)


if __name__ == "__main__":
    mcp.run()
