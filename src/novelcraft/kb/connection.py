"""Neo4j / DozerDB connection manager with automatic database-per-project capability probing."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Literal

from neo4j import Driver, GraphDatabase, Session

logger = logging.getLogger(__name__)

IsolationMode = Literal["database", "property"]
VALID_DB_NAME_RE = re.compile(r"^[a-z][a-z0-9]{2,62}$")


class Neo4jConnectionManager:
    """Manages Neo4j Bolt connectivity and database-vs-property isolation mode."""

    def __init__(
        self,
        uri: str,
        user: str,
        password: str,
        requested_mode: Literal["auto", "database", "property"] = "auto",
    ) -> None:
        self.uri = uri
        self.user = user
        self._password = password
        self.requested_mode = requested_mode
        self._driver: Driver | None = None
        self._detected_mode: IsolationMode | None = None

    @property
    def driver(self) -> Driver:
        if self._driver is None:
            self._driver = GraphDatabase.driver(self.uri, auth=(self.user, self._password))
        return self._driver

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()
            self._driver = None

    def verify_connectivity(self) -> bool:
        try:
            self.driver.verify_connectivity()
            return True
        except Exception:
            return False

    def resolve_isolation_mode(self) -> IsolationMode:
        """Probe server for multi-database support (DozerDB / Enterprise) unless explicitly forced."""
        if self.requested_mode in ("database", "property"):
            self._detected_mode = self.requested_mode
            return self._detected_mode

        if self._detected_mode is not None:
            return self._detected_mode

        try:
            with self.driver.session(database="system") as session:
                records = list(session.run("SHOW DATABASES YIELD name"))
                # On DozerDB & Neo4j Enterprise, creating/showing system databases succeeds;
                # verify CREATE DATABASE privilege via a harmless dry check on edition/components.
                comp = session.run(
                    "CALL dbms.components() YIELD name, edition RETURN name, edition"
                ).data()
                editions = " ".join(str(r.get("edition", "")).lower() for r in comp)
                names = " ".join(str(r.get("name", "")).lower() for r in comp)
                if "enterprise" in editions or "dozerdb" in names or "dozer" in editions:
                    self._detected_mode = "database"
                else:
                    # Probe whether DozerDB plugin is active by testing SHOW DATABASES + creating/checking metadata
                    # DozerDB reports community edition in some builds but supports CREATE DATABASE.
                    probe_name = "ncprobe000"
                    try:
                        session.run(f"CREATE DATABASE `{probe_name}` IF NOT EXISTS")
                        session.run(f"DROP DATABASE `{probe_name}` IF EXISTS")
                        self._detected_mode = "database"
                    except Exception:
                        self._detected_mode = "property"
                logger.info(
                    "Neo4j isolation mode resolved to %s (databases visible: %d)",
                    self._detected_mode,
                    len(records),
                )
        except Exception as exc:
            logger.warning("Multi-database probe fell back to property mode: %s", exc)
            self._detected_mode = "property"
        return self._detected_mode

    @staticmethod
    def validate_db_name(db_name: str) -> str:
        if not VALID_DB_NAME_RE.match(db_name):
            raise ValueError(f"Invalid Neo4j database name: {db_name!r}")
        return db_name

    def ensure_project_database(self, db_name: str) -> str:
        """Ensure dedicated database exists in database mode, or return 'neo4j' in property mode."""
        mode = self.resolve_isolation_mode()
        if mode == "property":
            return "neo4j"
        safe = self.validate_db_name(db_name)
        import time

        with self.driver.session(database="system") as session:
            session.run(f"CREATE DATABASE `{safe}` IF NOT EXISTS")
            deadline = time.time() + 15.0
            while time.time() < deadline:
                rows = session.run(
                    "SHOW DATABASES YIELD name, currentStatus WHERE name = $name RETURN currentStatus",
                    {"name": safe},
                ).data()
                if rows and str(rows[0].get("currentStatus", "")).lower() == "online":
                    break
                time.sleep(0.1)
        return safe

    def drop_project_database(self, db_name: str) -> None:
        mode = self.resolve_isolation_mode()
        if mode != "database":
            return
        safe = self.validate_db_name(db_name)
        with self.driver.session(database="system") as session:
            session.run(f"DROP DATABASE `{safe}` IF EXISTS")

    @contextmanager
    def session(self, database: str = "neo4j") -> Iterator[Session]:
        mode = self.resolve_isolation_mode()
        target_db = database if mode == "database" else "neo4j"
        with self.driver.session(database=target_db) as sess:
            yield sess
