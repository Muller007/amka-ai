"""Explicit PostgreSQL configuration; never connect or create schema at import."""

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError
from sqlalchemy.orm import sessionmaker


def database_url(value: str | None = None) -> str:
    candidate = value or os.environ.get("AMKA_DATABASE_URL")
    if not candidate:
        raise ValueError("AMKA_DATABASE_URL is required.")
    try:
        parsed = make_url(candidate)
    except ArgumentError:
        raise ValueError("AMKA_DATABASE_URL must be a valid PostgreSQL DSN.") from None
    if parsed.drivername != "postgresql+psycopg":
        raise ValueError("Use the explicit postgresql+psycopg database driver.")
    return candidate


def database_connect_args():
    schema = os.environ.get("AMKA_DATABASE_SCHEMA", "public")
    if schema not in ("public", "amka_private"):
        raise ValueError(
            "Use public for local tests or amka_private for hosted deployments."
        )
    args = {"connect_timeout": 5}
    if schema == "amka_private":
        args["options"] = "-c search_path=amka_private,pg_catalog"
    return args


def make_sessions(url: str | None = None):
    engine = create_engine(
        database_url(url),
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        pool_timeout=5,
        connect_args=database_connect_args(),
        hide_parameters=True,
    )
    return sessionmaker(engine, expire_on_commit=False)
