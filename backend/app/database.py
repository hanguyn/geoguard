from os import environ
from pathlib import Path

from sqlalchemy import URL, create_engine, inspect
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

DB_PATH = Path(environ.get("GEOGUARD_DB_PATH", Path(__file__).resolve().parents[1] / "geoguard.db"))
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(URL.create("sqlite", database=str(DB_PATH)))
SessionLocal = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass


def initialize_database(db_engine: Engine = engine) -> None:
    from .models import TestRun

    with db_engine.begin() as connection:
        # Explicitly start a SQLite transaction before DDL and serialize startup migrations.
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        inspector = inspect(connection)
        if inspector.has_table("test_runs"):
            columns = {column["name"] for column in inspector.get_columns("test_runs")}
            if "reason" not in columns:
                connection.exec_driver_sql("ALTER TABLE test_runs RENAME TO test_runs_legacy")
                TestRun.__table__.create(connection)
                connection.exec_driver_sql(
                    """
                    INSERT INTO test_runs (
                        id, created_at, device_latitude, device_longitude,
                        target_latitude, target_longitude, accuracy_m, distance_m,
                        status, source_label, reason
                    )
                    SELECT id, created_at, device_latitude, device_longitude,
                        target_latitude, target_longitude, accuracy_m, distance_m,
                        status, 'Ca đánh giá trước Tuần 3',
                        'Kết quả đã lưu trước khi có giải thích chi tiết.'
                    FROM test_runs_legacy
                    """
                )
                connection.exec_driver_sql("DROP TABLE test_runs_legacy")
        Base.metadata.create_all(connection)
