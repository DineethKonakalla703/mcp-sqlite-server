"""Automated tests for SQLite database transactions, ACID compliance,

concurrency, connection cleanup, and rollback guarantees.
"""

import concurrent.futures
import sqlite3
import threading
import time
from pathlib import Path
import pytest

from src.database import (
    DatabaseError,
    ProjectNotFoundError,
    TaskNotFoundError,
    create_task,
    get_db_connection,
    get_task,
    get_task_summary,
    init_db,
    list_tasks,
    update_task_status,
)


@pytest.fixture
def transaction_db(tmp_path: Path) -> Path:
    """Fixture providing a fresh isolated database for transaction tests."""
    db_file = tmp_path / "transaction_test.db"
    init_db(db_file)
    with get_db_connection(db_file) as conn:
        with conn:
            conn.execute("INSERT INTO projects (name, description) VALUES ('Core Project', 'Test project')")
    return db_file


class TestDatabaseTransactions:
    """Rigorous verification of ACID transactions, persistence, and concurrency."""

    def test_successful_task_creation_and_reopen_persistence(self, transaction_db: Path):
        """Verify writes are durably committed and survive connection close/reopen."""
        # 1. Create task
        created = create_task(
            title="Durable Task",
            description="Must persist after reopen",
            priority="urgent",
            due_date="2026-12-31",
            project_id=1,
            database_path=transaction_db,
        )
        task_id = created["id"]
        assert task_id > 0

        # 2. Reopen fresh connection from disk
        with get_db_connection(transaction_db) as conn:
            row = conn.execute("SELECT id, title, priority, status FROM tasks WHERE id = ?", (task_id,)).fetchone()
            assert row is not None
            assert row["title"] == "Durable Task"
            assert row["priority"] == "urgent"
            assert row["status"] == "pending"

            # Check junction table
            tp_row = conn.execute("SELECT project_id FROM task_projects WHERE task_id = ?", (task_id,)).fetchone()
            assert tp_row is not None
            assert tp_row["project_id"] == 1

    def test_invalid_foreign_key_reference_rollback(self, transaction_db: Path):
        """Verify referencing a nonexistent project rolls back the task insert completely."""
        initial_tasks = list_tasks(database_path=transaction_db)
        initial_count = len(initial_tasks)

        with pytest.raises(ProjectNotFoundError):
            create_task(
                title="Should Fail",
                description="Nonexistent project ID",
                project_id=99999,
                database_path=transaction_db,
            )

        # Confirm zero records were created in tasks or task_projects
        after_tasks = list_tasks(database_path=transaction_db)
        assert len(after_tasks) == initial_count

        with get_db_connection(transaction_db) as conn:
            orphan_tasks = conn.execute("SELECT COUNT(*) FROM tasks WHERE title = 'Should Fail'").fetchone()[0]
            assert orphan_tasks == 0
            orphan_tp = conn.execute("SELECT COUNT(*) FROM task_projects WHERE project_id = 99999").fetchone()[0]
            assert orphan_tp == 0

    def test_direct_foreign_key_violation_rollback(self, transaction_db: Path):
        """Verify low-level foreign key integrity check triggers rollback."""
        with pytest.raises(sqlite3.IntegrityError):
            with get_db_connection(transaction_db) as conn:
                with conn:
                    # Insert task directly
                    cursor = conn.execute("INSERT INTO tasks (title) VALUES ('Direct FK Test')")
                    task_id = cursor.lastrowid
                    # Intentionally violate foreign key in junction table
                    conn.execute("INSERT INTO task_projects (task_id, project_id) VALUES (?, ?)", (task_id, 88888))

        # Verify the entire transaction rolled back
        with get_db_connection(transaction_db) as conn:
            row = conn.execute("SELECT * FROM tasks WHERE title = 'Direct FK Test'").fetchone()
            assert row is None

    def test_rollback_after_explicit_exception(self, transaction_db: Path):
        """Verify context manager executes rollback when an exception occurs inside block."""
        with pytest.raises(RuntimeError, match="Simulated crash"):
            with get_db_connection(transaction_db) as conn:
                with conn:
                    conn.execute("INSERT INTO tasks (title) VALUES ('Should Be Rolled Back')")
                    raise RuntimeError("Simulated crash")

        # Confirm row was rolled back
        with get_db_connection(transaction_db) as conn:
            row = conn.execute("SELECT * FROM tasks WHERE title = 'Should Be Rolled Back'").fetchone()
            assert row is None

    def test_concurrent_reads(self, transaction_db: Path):
        """Verify multiple threads can read concurrently without blocking or errors."""
        create_task(title="Task A", priority="high", database_path=transaction_db)
        create_task(title="Task B", priority="medium", database_path=transaction_db)

        def read_worker():
            results = []
            for _ in range(10):
                tasks = list_tasks(database_path=transaction_db)
                summary = get_task_summary(database_path=transaction_db)
                results.append((len(tasks), summary["total_tasks"]))
                time.sleep(0.005)
            return results

        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            futures = [executor.submit(read_worker) for _ in range(5)]
            for future in concurrent.futures.as_completed(futures):
                res = future.result()
                assert len(res) == 10
                assert all(count >= 2 for count, _ in res)

    def test_concurrent_writes_with_busy_timeout(self, transaction_db: Path):
        """Verify multiple threads can perform sequential transactions safely without corruption."""
        def write_worker(worker_id: int):
            created_ids = []
            for i in range(5):
                t = create_task(
                    title=f"Worker {worker_id} Task {i}",
                    priority="low",
                    database_path=transaction_db,
                )
                created_ids.append(t["id"])
                time.sleep(0.005)
            return created_ids

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(write_worker, i) for i in range(4)]
            all_created_ids = []
            for future in concurrent.futures.as_completed(futures):
                all_created_ids.extend(future.result())

        assert len(all_created_ids) == 20
        # All IDs must be unique
        assert len(set(all_created_ids)) == 20

        # Verify all 20 records exist in the database
        all_tasks = list_tasks(limit=100, database_path=transaction_db)
        assert len(all_tasks) == 20

    def test_database_locking_and_timeout(self, transaction_db: Path):
        """Verify busy_timeout handles a temporarily locked table."""
        lock_held_event = threading.Event()
        release_lock_event = threading.Event()

        def lock_holder():
            conn = sqlite3.connect(str(transaction_db), timeout=1.0)
            conn.execute("BEGIN EXCLUSIVE TRANSACTION")
            conn.execute("INSERT INTO tasks (title) VALUES ('Locking Task')")
            lock_held_event.set()
            release_lock_event.wait(timeout=2.0)
            conn.commit()
            conn.close()

        holder_thread = threading.Thread(target=lock_holder)
        holder_thread.start()

        try:
            assert lock_held_event.wait(timeout=1.5)
            # Second connection attempts write while lock is held
            t0 = time.time()
            # Release after a brief 0.2s pause so second write succeeds within busy_timeout
            def delayed_release():
                time.sleep(0.2)
                release_lock_event.set()
            threading.Thread(target=delayed_release).start()

            created = create_task(title="Lock Wait Task", database_path=transaction_db)
            elapsed = time.time() - t0
            assert created["title"] == "Lock Wait Task"
            assert elapsed >= 0.15  # Waited for lock to be released
        finally:
            release_lock_event.set()
            holder_thread.join()

    def test_connection_cleanup_after_error(self, transaction_db: Path):
        """Verify database connection file handle is closed even when queries raise errors."""
        try:
            with get_db_connection(transaction_db) as conn:
                conn.execute("SELECT * FROM non_existent_table")
        except sqlite3.OperationalError:
            pass

        # Should be able to connect and write immediately because previous connection was closed
        created = create_task(title="Post-Error Task", database_path=transaction_db)
        assert created["title"] == "Post-Error Task"
