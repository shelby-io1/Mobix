"""In-app notification service (stock alerts, warranty, repairs...)."""

from __future__ import annotations

from sqlalchemy import select

from ..models.notification import Notification
from ..repositories.base import BaseRepository
from .base import ServiceBase
from .inventory_service import InventoryService


class NotificationService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.repo = BaseRepository[Notification](self.session)
        self.repo.model = Notification
        self.inventory = InventoryService(self.session, self.current_user)

    def list_notifications(
        self, limit: int = 100, unread_only: bool = False
    ) -> list[Notification]:
        stmt = select(Notification).order_by(Notification.created_at.desc())
        if unread_only:
            stmt = stmt.where(Notification.is_read.is_(False))
        return list(self.session.scalars(stmt.limit(limit)).all())

    def unread_count(self) -> int:
        stmt = select(Notification).where(Notification.is_read.is_(False))
        return len(list(self.session.scalars(stmt).all()))

    def mark_read(self, notification_id: int) -> None:
        notification = self.repo.get(notification_id)
        if notification:
            notification.is_read = True
            self.session.flush()

    def mark_all_read(self) -> None:
        for n in self.list_notifications(unread_only=True):
            n.is_read = True
        self.session.flush()

    def _existing_unread(self, notification_type: str, title: str) -> bool:
        stmt = select(Notification.id).where(
            Notification.notification_type == notification_type,
            Notification.title == title,
            Notification.is_read.is_(False),
        )
        return self.session.scalar(stmt) is not None

    def generate_stock_alerts(self) -> list[Notification]:
        """Create low-stock / out-of-stock alerts (skips existing unread ones)."""
        created: list[Notification] = []

        for product, quantity in self.inventory.low_stock():
            title = f"Low stock: {product.name}"
            if self._existing_unread("LOW_STOCK", title):
                continue
            notification = Notification(
                user_id=self.current_user.id if self.current_user else None,
                notification_type="LOW_STOCK",
                title=title,
                message=(
                    f"Only {quantity} left (minimum {product.minimum_stock}). "
                    "Consider restocking."
                ),
            )
            self.session.add(notification)
            created.append(notification)

        for product, _quantity in self.inventory.out_of_stock():
            title = f"Out of stock: {product.name}"
            if self._existing_unread("OUT_OF_STOCK", title):
                continue
            notification = Notification(
                user_id=self.current_user.id if self.current_user else None,
                notification_type="OUT_OF_STOCK",
                title=title,
                message="This product is currently out of stock.",
            )
            self.session.add(notification)
            created.append(notification)

        if created:
            self.session.flush()
        return created
