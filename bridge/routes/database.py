"""Safe, admin-authorized read-only Database Explorer endpoints."""

import sqlite3
from typing import Any, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query

from bridge.auth import require_admin_auth
from bridge.config import DB_PATH
from src.database import escape_like_pattern

router = APIRouter(
    prefix="/api/database",
    tags=["database"],
    dependencies=[Depends(require_admin_auth)],
)

ALLOWED_TABLES = {"tasks", "projects", "task_projects"}


def get_readonly_connection() -> sqlite3.Connection:
    """Return a cross-platform SQLite connection configured strictly read-only."""
    if not DB_PATH.exists():
        raise FileNotFoundError(f"SQLite database not found at {DB_PATH}")
    db_uri = f"{DB_PATH.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(db_uri, uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


@router.get("/overview")
async def get_database_overview():
    """Return database schema structure, table names, and record counts."""
    if not DB_PATH.exists():
        return {"tables": {}, "db_path": DB_PATH.name}

    conn: Optional[sqlite3.Connection] = None
    try:
        conn = get_readonly_connection()
        cursor = conn.cursor()

        tables_data = {}
        for table in ["tasks", "projects", "task_projects"]:
            cursor.execute(f"SELECT COUNT(*) FROM {table}")
            count = cursor.fetchone()[0]

            cursor.execute(f"PRAGMA table_info({table})")
            columns = [
                {
                    "cid": col["cid"],
                    "name": col["name"],
                    "type": col["type"],
                    "notnull": bool(col["notnull"]),
                    "dflt_value": col["dflt_value"],
                    "pk": bool(col["pk"]),
                }
                for col in cursor.fetchall()
            ]

            cursor.execute(f"PRAGMA foreign_key_list({table})")
            fks = [
                {
                    "id": fk["id"],
                    "table": fk["table"],
                    "from": fk["from"],
                    "to": fk["to"],
                    "on_delete": fk["on_delete"],
                }
                for fk in cursor.fetchall()
            ]

            tables_data[table] = {
                "name": table,
                "count": count,
                "columns": columns,
                "foreign_keys": fks,
            }

        return {"tables": tables_data, "db_path": DB_PATH.name}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Database query error: {exc}")
    finally:
        if conn is not None:
            conn.close()


@router.get("/tables/{table_name}")
async def get_table_records(
    table_name: str,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    search: Optional[str] = None,
):
    """Retrieve paginated rows for a specific table with optional search."""
    if table_name not in ALLOWED_TABLES:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid table '{table_name}'. Allowed: {sorted(ALLOWED_TABLES)}",
        )

    if not DB_PATH.exists():
        return {"table": table_name, "total": 0, "limit": limit, "offset": offset, "rows": []}

    conn: Optional[sqlite3.Connection] = None
    try:
        conn = get_readonly_connection()
        cursor = conn.cursor()
        cleaned_search = search.strip() if search else ""
        search_param = f"%{escape_like_pattern(cleaned_search)}%" if cleaned_search else None

        if table_name == "tasks":
            base_query = (
                "SELECT t.id, t.title, t.description, t.status, t.priority, t.due_date, t.created_at, "
                "p.id AS project_id, p.name AS project_name "
                "FROM tasks t "
                "LEFT JOIN task_projects tp ON t.id = tp.task_id "
                "LEFT JOIN projects p ON tp.project_id = p.id "
            )
            params: List[Any] = []
            if search_param is not None:
                base_query += "WHERE t.title LIKE ? ESCAPE '\\' OR t.description LIKE ? ESCAPE '\\' "
                params.extend([search_param, search_param])
            base_query += "ORDER BY t.id DESC LIMIT ? OFFSET ?"
            params.extend([limit, offset])

            cursor.execute(base_query, params)
            rows = [dict(r) for r in cursor.fetchall()]

            count_query = "SELECT COUNT(*) FROM tasks "
            count_params: List[Any] = []
            if search_param is not None:
                count_query += "WHERE title LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\' "
                count_params.extend([search_param, search_param])
            cursor.execute(count_query, count_params)
            total = cursor.fetchone()[0]

        elif table_name == "projects":
            base_query = (
                "SELECT p.id, p.name, p.description, p.created_at, "
                "COUNT(tp.task_id) AS task_count "
                "FROM projects p "
                "LEFT JOIN task_projects tp ON p.id = tp.project_id "
            )
            params = []
            if search_param is not None:
                base_query += "WHERE p.name LIKE ? ESCAPE '\\' OR p.description LIKE ? ESCAPE '\\' "
                params.extend([search_param, search_param])
            base_query += "GROUP BY p.id ORDER BY p.id ASC LIMIT ? OFFSET ?"
            params.extend([limit, offset])

            cursor.execute(base_query, params)
            rows = [dict(r) for r in cursor.fetchall()]

            count_query = "SELECT COUNT(*) FROM projects "
            count_params = []
            if search_param is not None:
                count_query += "WHERE name LIKE ? ESCAPE '\\' OR description LIKE ? ESCAPE '\\' "
                count_params.extend([search_param, search_param])
            cursor.execute(count_query, count_params)
            total = cursor.fetchone()[0]

        else:  # task_projects
            base_query = (
                "SELECT tp.task_id, t.title AS task_title, tp.project_id, p.name AS project_name "
                "FROM task_projects tp "
                "JOIN tasks t ON tp.task_id = t.id "
                "JOIN projects p ON tp.project_id = p.id "
            )
            params = []
            if search_param is not None:
                base_query += "WHERE t.title LIKE ? ESCAPE '\\' OR p.name LIKE ? ESCAPE '\\' "
                params.extend([search_param, search_param])
            base_query += "LIMIT ? OFFSET ?"
            params.extend([limit, offset])

            cursor.execute(base_query, params)
            rows = [dict(r) for r in cursor.fetchall()]

            count_query = (
                "SELECT COUNT(*) FROM task_projects tp "
                "JOIN tasks t ON tp.task_id = t.id "
                "JOIN projects p ON tp.project_id = p.id "
            )
            count_params = []
            if search_param is not None:
                count_query += "WHERE t.title LIKE ? ESCAPE '\\' OR p.name LIKE ? ESCAPE '\\' "
                count_params.extend([search_param, search_param])
            cursor.execute(count_query, count_params)
            total = cursor.fetchone()[0]

        return {
            "table": table_name,
            "total": total,
            "limit": limit,
            "offset": offset,
            "rows": rows,
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Error reading records: {exc}")
    finally:
        if conn is not None:
            conn.close()
