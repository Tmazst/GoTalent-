from pathlib import Path
from flask_migrate import upgrade
from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateTable
from app import create_app
from app.extensions import db

def test_mysql_engine_options():
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only",
        "SQLALCHEMY_DATABASE_URI": "mysql+pymysql://test:test@127.0.0.1/gotalent_db?charset=utf8mb4"})
    with app.app_context():
        assert db.engine.dialect.name == "mysql"
        assert db.engine.pool.size() == 2
        assert db.engine.url.query["charset"] == "utf8mb4"

def test_mysql_ddl_compiles():
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only",
        "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:"})
    with app.app_context():
        statements = [str(CreateTable(t).compile(dialect=mysql.dialect())) for t in db.metadata.sorted_tables]
        assert len(statements) == 21
        assert all("CREATE TABLE" in s for s in statements)
        assert any("NUMERIC(14, 2)" in s for s in statements)

def test_mysql_migration_offline(capsys):
    app = create_app({"TESTING": True, "SECRET_KEY": "test-only",
        "SQLALCHEMY_DATABASE_URI": "mysql+pymysql://test:test@127.0.0.1/gotalent_db?charset=utf8mb4"})
    with app.app_context():
        upgrade(directory=str(Path(__file__).resolve().parents[1] / "migrations"), sql=True)
    sql = capsys.readouterr().out
    assert "CREATE TABLE" in sql and "financial_ledger_entry" in sql
    assert "adacc5a8769d" in sql and "c3b4e207a912" in sql and "91d2e7ac9f30" in sql
