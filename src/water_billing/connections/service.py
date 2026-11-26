"""Connection management service [BR-01..BR-05]."""

from typing import Dict, List, Optional
from ..domain.models import Connection
from ..domain.enums import SupplyStatus
from ..domain.exceptions import ConnectionNotFoundError, ValidationError
from ..infrastructure.database import DatabaseManager


class ConnectionService:
    """Manages registered water and sewerage connections."""

    def __init__(self, db: DatabaseManager):
        self.db = db

    def register_connection(self, conn: Connection) -> None:
        """Registers a new connection or updates existing connection record."""
        with self.db.session() as session:
            session.execute(
                """
                INSERT INTO connections (
                    connection_id, consumer_name, category, pipe_size_mm,
                    sewerage_available, borewell_present, rainwater_harvesting,
                    flat_count, contract_demand_kl, registration_date, status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(connection_id) DO UPDATE SET
                    consumer_name=excluded.consumer_name,
                    category=excluded.category,
                    pipe_size_mm=excluded.pipe_size_mm,
                    sewerage_available=excluded.sewerage_available,
                    borewell_present=excluded.borewell_present,
                    rainwater_harvesting=excluded.rainwater_harvesting,
                    flat_count=excluded.flat_count,
                    contract_demand_kl=excluded.contract_demand_kl,
                    status=excluded.status
                """,
                (
                    conn.connection_id,
                    conn.consumer_name,
                    conn.category.value,
                    conn.pipe_size_mm,
                    1 if conn.sewerage_available else 0,
                    1 if conn.borewell_present else 0,
                    1 if conn.rainwater_harvesting else 0,
                    conn.flat_count,
                    float(conn.contract_demand_kl),
                    conn.registration_date.isoformat(),
                    conn.status.value,
                ),
            )

    def register_batch(self, connections: List[Connection]) -> None:
        for c in connections:
            self.register_connection(c)

    def get_connection(self, connection_id: str) -> Connection:
        """Retrieves connection by ID."""
        with self.db.session() as session:
            cursor = session.execute(
                "SELECT * FROM connections WHERE connection_id = ?",
                (connection_id,),
            )
            row = cursor.fetchone()
            if not row:
                raise ConnectionNotFoundError(f"Connection not found: {connection_id}")
            return self._row_to_connection(row)

    def get_all_connections(self) -> List[Connection]:
        """Retrieves all registered connections."""
        with self.db.session() as session:
            cursor = session.execute("SELECT * FROM connections ORDER BY connection_id ASC")
            return [self._row_to_connection(r) for r in cursor.fetchall()]

    def update_status(self, connection_id: str, new_status: SupplyStatus) -> None:
        """Updates supply status of a connection [BR-33]."""
        with self.db.session() as session:
            cursor = session.execute(
                "UPDATE connections SET status = ? WHERE connection_id = ?",
                (new_status.value, connection_id),
            )
            if cursor.rowcount == 0:
                raise ConnectionNotFoundError(f"Cannot update status; connection not found: {connection_id}")

    @staticmethod
    def _row_to_connection(row) -> Connection:
        from ..domain.enums import ConsumerCategory, SupplyStatus
        from decimal import Decimal
        from datetime import datetime
        return Connection(
            connection_id=row["connection_id"],
            consumer_name=row["consumer_name"],
            category=ConsumerCategory(row["category"]),
            pipe_size_mm=row["pipe_size_mm"],
            sewerage_available=bool(row["sewerage_available"]),
            borewell_present=bool(row["borewell_present"]),
            rainwater_harvesting=bool(row["rainwater_harvesting"]),
            flat_count=row["flat_count"],
            contract_demand_kl=Decimal(str(row["contract_demand_kl"])),
            registration_date=datetime.strptime(row["registration_date"], "%Y-%m-%d").date(),
            status=SupplyStatus(row["status"]),
        )

