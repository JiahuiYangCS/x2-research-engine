import sqlite3
from contextlib import closing


def record_numbers(output_dir, prefix, record_ids):
    """Assign local record numbers in discovery order and retain past assignments."""
    keys = [str(record_id) for record_id in record_ids]
    if not keys:
        return {}

    output_dir.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(output_dir / "record_numbers.sqlite3")) as database, database:
        database.execute("BEGIN IMMEDIATE")
        database.execute("""
            CREATE TABLE IF NOT EXISTS record_numbers (
                prefix TEXT NOT NULL,
                record_id TEXT NOT NULL,
                number INTEGER NOT NULL,
                PRIMARY KEY (prefix, record_id),
                UNIQUE (prefix, number)
            )
        """)
        assigned = dict(database.execute(
            "SELECT record_id, number FROM record_numbers WHERE prefix = ?", (prefix,),
        ))
        next_number = max(assigned.values(), default=0) + 1
        new_records = []
        for key in keys:
            if key not in assigned:
                assigned[key] = next_number
                new_records.append((prefix, key, next_number))
                next_number += 1
        database.executemany("INSERT INTO record_numbers VALUES (?, ?, ?)", new_records)

    return {key: f"{prefix}{assigned[key]:04d}" for key in keys}
