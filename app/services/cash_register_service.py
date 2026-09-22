"""Cash register service: sessions, opening/closing and variance.

Sales, expenses, refunds and supplier/customer payments automatically
attach a cash transaction to the currently open session (best-effort:
no session means no record). The expected closing amount is computed
from the opening cash plus every recorded cash movement, and the
difference is stored when the session is closed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ..core.constants import (
    AUDIT_CASH_REGISTER_CLOSED,
    AUDIT_CASH_REGISTER_OPENED,
)
from ..core.exceptions import BusinessRuleError, ValidationError
from ..models.cash_register import (
    CashRegisterSession,
    CashRegisterTransaction,
)
from ..models.enums import CashSessionStatus, CashTransactionType
from ..repositories.cash_register_repository import (
    CashRegisterSessionRepository,
    CashRegisterTransactionRepository,
)
from .audit_service import AuditService
from .base import ServiceBase


@dataclass
class CashRegisterOpenData:
    opening_cash: float = 0.0
    notes: str | None = None


class CashRegisterService(ServiceBase):
    def __init__(self, session=None, current_user=None):
        super().__init__(session, current_user)
        self.session_repo = CashRegisterSessionRepository(self.session)
        self.txn_repo = CashRegisterTransactionRepository(self.session)

    # ---- Session lifecycle ----
    def open_session(
        self, opening_cash: float = 0.0, notes: str | None = None
    ) -> CashRegisterSession:
        self.require_permission("CASH_REGISTER_MANAGE")
        if self.current_session() is not None:
            raise BusinessRuleError("A cash register session is already open.")
        if opening_cash < 0:
            raise ValidationError("Opening cash cannot be negative.")
        with self.begin_nested():
            session = CashRegisterSession(
                opened_by=self.current_user.id if self.current_user else None,
                opened_at=datetime.now(),
                opened_cash=round(opening_cash, 2),
                status=CashSessionStatus.OPEN,
                notes=notes,
            )
            self.session_repo.add(session)
            self._record(
                session,
                CashTransactionType.OPENING,
                round(opening_cash, 2),
                reference="opening",
                description="Opening cash",
            )
            AuditService(self.session, self.current_user).log(
                AUDIT_CASH_REGISTER_OPENED,
                "CashRegister",
                session.id,
                f"Register opened with {opening_cash:.2f}",
            )
        return session

    def close_session(
        self,
        session_id: int,
        actual_closing: float = 0.0,
        notes: str | None = None,
    ) -> CashRegisterSession:
        self.require_permission("CASH_REGISTER_MANAGE")
        session = self.session_repo.get_or_404(session_id)
        if CashSessionStatus(session.status) == CashSessionStatus.CLOSED:
            raise BusinessRuleError("This cash register session is already closed.")
        if actual_closing < 0:
            raise ValidationError("Actual closing cash cannot be negative.")
        with self.begin_nested():
            expected = self.expected_closing(session)
            actual = round(actual_closing, 2)
            session.expected_closing = expected
            session.actual_closing = actual
            session.difference = round(actual - expected, 2)
            session.closed_at = datetime.now()
            session.status = CashSessionStatus.CLOSED
            if notes:
                session.notes = notes
            AuditService(self.session, self.current_user).log(
                AUDIT_CASH_REGISTER_CLOSED,
                "CashRegister",
                session.id,
                f"Register closed. Expected {expected:.2f}, actual {actual:.2f}, "
                f"difference {session.difference:.2f}",
            )
        return session

    def current_session(self) -> CashRegisterSession | None:
        return self.session_repo.open_session()

    def expected_closing(self, session: CashRegisterSession) -> float:
        """Opening cash plus every recorded cash movement (excluding OPENING)."""
        total = float(session.opened_cash or 0)
        for txn in session.transactions:
            if CashTransactionType(txn.transaction_type) == CashTransactionType.OPENING:
                continue
            total += float(txn.amount or 0)
        return round(total, 2)

    # ---- Recording ----
    def _record(
        self,
        session: CashRegisterSession,
        txn_type: CashTransactionType,
        amount: float,
        reference: str | None = None,
        description: str | None = None,
    ) -> CashRegisterTransaction:
        txn = CashRegisterTransaction(
            session_id=session.id,
            transaction_type=txn_type,
            amount=round(amount, 2),
            reference=reference,
            description=description,
            created_by=self.current_user.id if self.current_user else None,
        )
        self.txn_repo.add(txn)
        return txn

    def _record_if_open(
        self,
        txn_type: CashTransactionType,
        amount: float,
        reference: str | None = None,
        description: str | None = None,
    ) -> CashRegisterTransaction | None:
        session = self.current_session()
        if session is None:
            return None
        return self._record(session, txn_type, amount, reference, description)

    def record_cash_sale(
        self, amount: float, reference: str | None = None, description: str | None = None
    ) -> CashRegisterTransaction | None:
        """Cash received from a POS sale."""
        return self._record_if_open(
            CashTransactionType.CASH_SALE, amount, reference, description
        )

    def record_cash_refund(
        self, amount: float, reference: str | None = None, description: str | None = None
    ) -> CashRegisterTransaction | None:
        """Cash paid back to a customer on a return."""
        return self._record_if_open(
            CashTransactionType.CASH_REFUND, -amount, reference, description
        )

    def record_cash_expense(
        self, amount: float, reference: str | None = None, description: str | None = None
    ) -> CashRegisterTransaction | None:
        """Cash paid out for an expense."""
        return self._record_if_open(
            CashTransactionType.CASH_EXPENSE, -amount, reference, description
        )

    def record_customer_payment(
        self, amount: float, reference: str | None = None, description: str | None = None
    ) -> CashRegisterTransaction | None:
        """Cash received against a customer's credit balance."""
        return self._record_if_open(
            CashTransactionType.CUSTOMER_PAYMENT, amount, reference, description
        )

    def record_supplier_payment(
        self, amount: float, reference: str | None = None, description: str | None = None
    ) -> CashRegisterTransaction | None:
        """Cash paid out to a supplier."""
        return self._record_if_open(
            CashTransactionType.SUPPLIER_PAYMENT, -amount, reference, description
        )

    def adjust_cash(
        self,
        session_id: int,
        amount: float,
        reason: str = "adjustment",
    ) -> CashRegisterTransaction:
        self.require_permission("CASH_REGISTER_MANAGE")
        session = self.session_repo.get_or_404(session_id)
        if CashSessionStatus(session.status) == CashSessionStatus.CLOSED:
            raise BusinessRuleError("Cannot adjust a closed cash register session.")
        return self._record(
            session,
            CashTransactionType.ADJUSTMENT,
            amount,
            reference=reason or "adjustment",
            description=reason,
        )

    # ---- Read side ----
    def list_sessions(
        self,
        limit: int = 100,
        start=None,
        end=None,
    ) -> list[CashRegisterSession]:
        self.require_permission("CASH_REGISTER_VIEW")
        return self.session_repo.list_sessions(limit, start, end)

    def transactions(self, session_id: int) -> list[CashRegisterTransaction]:
        self.require_permission("CASH_REGISTER_VIEW")
        return self.txn_repo.for_session(session_id)
