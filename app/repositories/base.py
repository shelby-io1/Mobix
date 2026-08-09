"""Generic repository with common data-access operations."""

from __future__ import annotations

from typing import Generic, TypeVar, Sequence

from sqlalchemy import select, func
from sqlalchemy.orm import Session

from ..core.exceptions import NotFoundError
from ..models.base import Base

ModelT = TypeVar("ModelT", bound=Base)


class BaseRepository(Generic[ModelT]):
    """Thin data-access layer bound to a single model."""

    model: type[ModelT]

    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self, record_id: int) -> ModelT | None:
        return self.session.get(self.model, record_id)

    def get_or_404(self, record_id: int) -> ModelT:
        record = self.get(record_id)
        if record is None:
            raise NotFoundError(f"{self.model.__name__} #{record_id} not found.")
        return record

    def add(self, record: ModelT) -> ModelT:
        self.session.add(record)
        self.session.flush()
        return record

    def delete(self, record: ModelT) -> None:
        self.session.delete(record)

    def list_all(self, limit: int | None = None, offset: int = 0) -> Sequence[ModelT]:
        stmt = select(self.model).order_by(self.model.id).offset(offset)
        if limit is not None:
            stmt = stmt.limit(limit)
        return self.session.scalars(stmt).all()

    def count(self) -> int:
        return self.session.scalar(select(func.count()).select_from(self.model)) or 0

    def query(self):
        return select(self.model)
