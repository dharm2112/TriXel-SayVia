"""Phase 7.5 modular payment gateway adapters: Disabled, FakeLocal (dev/test only), and Razorpay."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
import hashlib
import hmac
import json
from typing import Any, Protocol
from uuid import uuid4

from fastapi import HTTPException
import httpx

from app.config import Settings


@dataclass(frozen=True)
class GatewayOrderResult:
    provider_name: str
    provider_order_id: str
    amount_paise: int
    currency: str
    checkout_key_id: str | None
    mode: str
    raw_status: str


@dataclass(frozen=True)
class GatewayPaymentStatus:
    provider_name: str
    provider_order_id: str | None
    provider_payment_id: str | None
    status: str  # created, pending, authorized, captured, failed
    raw_status: str
    amount_paise: int | None = None
    currency: str | None = None


@dataclass(frozen=True)
class GatewayRefundResult:
    provider_name: str
    provider_refund_id: str
    provider_payment_id: str
    status: str  # pending_provider, confirmed, failed
    raw_status: str
    amount_paise: int


@dataclass(frozen=True)
class GatewayWebhookParsed:
    provider_name: str
    provider_event_id: str
    event_type: str
    provider_order_id: str | None
    provider_payment_id: str | None
    provider_refund_id: str | None
    status: str  # pending, authorized, captured, failed, refund_processed, refund_failed
    amount_paise: int | None
    currency: str | None
    hospital_id: str | None
    payment_id: str | None
    sanitized_payload: dict[str, object]


class PaymentProvider(Protocol):
    name: str

    def is_configured(self) -> bool: ...
    def create_order(self, *, amount: Decimal, currency: str, receipt: str, notes: dict[str, str]) -> GatewayOrderResult: ...
    def fetch_payment(self, *, provider_payment_id: str) -> GatewayPaymentStatus: ...
    def fetch_order_payments(self, *, provider_order_id: str) -> list[GatewayPaymentStatus]: ...
    def capture_payment(self, *, provider_payment_id: str, amount: Decimal, currency: str) -> GatewayPaymentStatus: ...
    def verify_checkout_signature(self, *, provider_order_id: str, provider_payment_id: str, signature: str) -> bool: ...
    def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool: ...
    def parse_webhook(self, *, raw_body: bytes, headers: dict[str, str]) -> GatewayWebhookParsed: ...
    def request_refund(self, *, provider_payment_id: str, amount: Decimal, notes: dict[str, str]) -> GatewayRefundResult: ...
    def fetch_refund(self, *, provider_refund_id: str) -> GatewayRefundResult: ...
    def fetch_settlements(self, *, count: int = 10) -> list[dict[str, object]]: ...


def _to_paise(amount: Decimal) -> int:
    return int((amount * Decimal("100")).quantize(Decimal("1")))


class DisabledPaymentProvider:
    name = "disabled"

    def is_configured(self) -> bool:
        return False

    def create_order(self, *, amount: Decimal, currency: str, receipt: str, notes: dict[str, str]) -> GatewayOrderResult:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "ONLINE_PAYMENT_DISABLED",
                "message": "Online payment gateway is disabled. Cash collection remains available.",
            },
        )

    def fetch_payment(self, *, provider_payment_id: str) -> GatewayPaymentStatus:
        raise HTTPException(status_code=503, detail={"code": "ONLINE_PAYMENT_DISABLED", "message": "Online payment gateway is disabled."})

    def fetch_order_payments(self, *, provider_order_id: str) -> list[GatewayPaymentStatus]:
        return []

    def capture_payment(self, *, provider_payment_id: str, amount: Decimal, currency: str) -> GatewayPaymentStatus:
        raise HTTPException(status_code=503, detail={"code": "ONLINE_PAYMENT_DISABLED", "message": "Online payment gateway is disabled."})

    def verify_checkout_signature(self, *, provider_order_id: str, provider_payment_id: str, signature: str) -> bool:
        return False

    def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool:
        return False

    def parse_webhook(self, *, raw_body: bytes, headers: dict[str, str]) -> GatewayWebhookParsed:
        raise HTTPException(status_code=503, detail={"code": "ONLINE_PAYMENT_DISABLED", "message": "Online payment gateway is disabled."})

    def request_refund(self, *, provider_payment_id: str, amount: Decimal, notes: dict[str, str]) -> GatewayRefundResult:
        raise HTTPException(status_code=503, detail={"code": "ONLINE_PAYMENT_DISABLED", "message": "Online payment gateway is disabled."})

    def fetch_refund(self, *, provider_refund_id: str) -> GatewayRefundResult:
        raise HTTPException(status_code=503, detail={"code": "ONLINE_PAYMENT_DISABLED", "message": "Online payment gateway is disabled."})

    def fetch_settlements(self, *, count: int = 10) -> list[dict[str, object]]:
        return []


class FakeLocalPaymentProvider:
    """Deterministic local dev/test provider. Rejected in production."""

    name = "fake_local"

    def __init__(self, settings: Settings) -> None:
        if settings.app_environment == "production":
            raise RuntimeError("FakeLocalPaymentProvider is strictly forbidden in production.")
        self._secret = "fake_local_test_secret"

    def is_configured(self) -> bool:
        return True

    def create_order(self, *, amount: Decimal, currency: str, receipt: str, notes: dict[str, str]) -> GatewayOrderResult:
        return GatewayOrderResult(
            provider_name="fake_local",
            provider_order_id=f"fl_ord_{uuid4().hex[:14]}",
            amount_paise=_to_paise(amount),
            currency=currency,
            checkout_key_id=None,
            mode="test",
            raw_status="created",
        )

    def fetch_payment(self, *, provider_payment_id: str) -> GatewayPaymentStatus:
        return GatewayPaymentStatus(
            provider_name="fake_local",
            provider_order_id=None,
            provider_payment_id=provider_payment_id,
            status="pending",
            raw_status="pending",
        )

    def fetch_order_payments(self, *, provider_order_id: str) -> list[GatewayPaymentStatus]:
        return []

    def capture_payment(self, *, provider_payment_id: str, amount: Decimal, currency: str) -> GatewayPaymentStatus:
        return GatewayPaymentStatus(
            provider_name="fake_local",
            provider_order_id=None,
            provider_payment_id=provider_payment_id,
            status="captured",
            raw_status="captured",
            amount_paise=_to_paise(amount),
            currency=currency,
        )

    def sign_checkout(self, *, provider_order_id: str, provider_payment_id: str) -> str:
        msg = f"{provider_order_id}|{provider_payment_id}".encode("utf-8")
        return hmac.new(self._secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    def verify_checkout_signature(self, *, provider_order_id: str, provider_payment_id: str, signature: str) -> bool:
        expected = self.sign_checkout(provider_order_id=provider_order_id, provider_payment_id=provider_payment_id)
        return hmac.compare_digest(expected, signature.strip())

    def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool:
        expected = hmac.new(self._secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature.strip())

    def parse_webhook(self, *, raw_body: bytes, headers: dict[str, str]) -> GatewayWebhookParsed:
        data = json.loads(raw_body.decode("utf-8"))
        notes = data.get("notes") or {}
        return GatewayWebhookParsed(
            provider_name="fake_local",
            provider_event_id=str(data.get("event_id") or f"fl_evt_{uuid4().hex[:12]}"),
            event_type=str(data.get("event") or "payment.captured"),
            provider_order_id=data.get("provider_order_id"),
            provider_payment_id=data.get("provider_payment_id"),
            provider_refund_id=data.get("provider_refund_id"),
            status=str(data.get("status") or "captured"),
            amount_paise=int(data["amount_paise"]) if data.get("amount_paise") is not None else None,
            currency=data.get("currency"),
            hospital_id=notes.get("hospital_id"),
            payment_id=notes.get("payment_id"),
            sanitized_payload={"event": data.get("event"), "status": data.get("status"), "order_id": data.get("provider_order_id")},
        )

    def request_refund(self, *, provider_payment_id: str, amount: Decimal, notes: dict[str, str]) -> GatewayRefundResult:
        return GatewayRefundResult(
            provider_name="fake_local",
            provider_refund_id=f"fl_rfnd_{uuid4().hex[:12]}",
            provider_payment_id=provider_payment_id,
            status="pending_provider",
            raw_status="pending",
            amount_paise=_to_paise(amount),
        )

    def fetch_refund(self, *, provider_refund_id: str) -> GatewayRefundResult:
        return GatewayRefundResult(
            provider_name="fake_local",
            provider_refund_id=provider_refund_id,
            provider_payment_id="",
            status="confirmed",
            raw_status="processed",
            amount_paise=0,
        )

    def fetch_settlements(self, *, count: int = 10) -> list[dict[str, object]]:
        return []


class RazorpayPaymentProvider:
    """Razorpay Standard Checkout, Orders, Webhooks, Refunds, and Settlements adapter."""

    name = "razorpay"

    def __init__(self, settings: Settings, *, transport: httpx.BaseTransport | None = None) -> None:
        self._key_id = (settings.razorpay_key_id or "").strip()
        self._key_secret = settings.razorpay_key_secret.get_secret_value().strip() if settings.razorpay_key_secret else ""
        self._webhook_secret = settings.razorpay_webhook_secret.get_secret_value().strip() if settings.razorpay_webhook_secret else ""
        self._base_url = settings.razorpay_base_url.rstrip("/")
        self._mode = settings.payment_mode
        self._timeout = settings.payment_timeout_seconds
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self._key_id and self._key_secret)

    def _require_credentials(self) -> None:
        if not self.is_configured():
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "PAYMENT_GATEWAY_NOT_CONFIGURED",
                    "message": "Razorpay credentials are not configured. Cash collection remains available.",
                },
            )

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self._base_url,
            auth=(self._key_id, self._key_secret),
            timeout=self._timeout,
            transport=self._transport,
        )

    def create_order(self, *, amount: Decimal, currency: str, receipt: str, notes: dict[str, str]) -> GatewayOrderResult:
        self._require_credentials()
        amount_paise = _to_paise(amount)
        try:
            with self._client() as client:
                resp = client.post(
                    "/orders",
                    json={"amount": amount_paise, "currency": currency.upper(), "receipt": receipt[:40], "notes": notes},
                )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail={"code": "GATEWAY_UNAVAILABLE", "message": "Payment gateway unreachable."}) from exc
        if resp.status_code >= 400:
            raise HTTPException(status_code=502, detail={"code": "GATEWAY_ORDER_FAILED", "message": "Unable to create Razorpay order."})
        body = resp.json()
        return GatewayOrderResult(
            provider_name="razorpay",
            provider_order_id=str(body["id"]),
            amount_paise=int(body.get("amount", amount_paise)),
            currency=str(body.get("currency", currency)),
            checkout_key_id=self._key_id,
            mode=self._mode,
            raw_status=str(body.get("status", "created")),
        )

    def fetch_payment(self, *, provider_payment_id: str) -> GatewayPaymentStatus:
        self._require_credentials()
        try:
            with self._client() as client:
                resp = client.get(f"/payments/{provider_payment_id}")
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail={"code": "GATEWAY_UNAVAILABLE", "message": "Payment gateway unreachable."}) from exc
        if resp.status_code >= 400:
            raise HTTPException(status_code=502, detail={"code": "GATEWAY_FETCH_FAILED", "message": "Unable to fetch Razorpay payment."})
        body = resp.json()
        raw_st = str(body.get("status", "created"))
        mapped = "captured" if raw_st == "captured" else ("authorized" if raw_st == "authorized" else ("failed" if raw_st == "failed" else "pending"))
        return GatewayPaymentStatus(
            provider_name="razorpay",
            provider_order_id=body.get("order_id"),
            provider_payment_id=str(body.get("id", provider_payment_id)),
            status=mapped,
            raw_status=raw_st,
            amount_paise=int(body["amount"]) if body.get("amount") is not None else None,
            currency=body.get("currency"),
        )

    def fetch_order_payments(self, *, provider_order_id: str) -> list[GatewayPaymentStatus]:
        self._require_credentials()
        try:
            with self._client() as client:
                resp = client.get(f"/orders/{provider_order_id}/payments")
        except httpx.HTTPError:
            return []
        if resp.status_code >= 400:
            return []
        items = resp.json().get("items", [])
        out: list[GatewayPaymentStatus] = []
        for body in items:
            raw_st = str(body.get("status", "created"))
            mapped = "captured" if raw_st == "captured" else ("authorized" if raw_st == "authorized" else ("failed" if raw_st == "failed" else "pending"))
            out.append(
                GatewayPaymentStatus(
                    provider_name="razorpay",
                    provider_order_id=body.get("order_id") or provider_order_id,
                    provider_payment_id=body.get("id"),
                    status=mapped,
                    raw_status=raw_st,
                    amount_paise=int(body["amount"]) if body.get("amount") is not None else None,
                    currency=body.get("currency"),
                )
            )
        return out

    def capture_payment(self, *, provider_payment_id: str, amount: Decimal, currency: str) -> GatewayPaymentStatus:
        self._require_credentials()
        amount_paise = _to_paise(amount)
        try:
            with self._client() as client:
                resp = client.post(
                    f"/payments/{provider_payment_id}/capture",
                    json={"amount": amount_paise, "currency": currency.upper()},
                )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail={"code": "GATEWAY_UNAVAILABLE", "message": "Payment gateway unreachable."}) from exc
        if resp.status_code >= 400:
            raise HTTPException(status_code=502, detail={"code": "GATEWAY_CAPTURE_FAILED", "message": "Unable to capture Razorpay payment."})
        body = resp.json()
        return GatewayPaymentStatus(
            provider_name="razorpay",
            provider_order_id=body.get("order_id"),
            provider_payment_id=str(body.get("id", provider_payment_id)),
            status="captured" if body.get("status") == "captured" else "pending",
            raw_status=str(body.get("status", "captured")),
            amount_paise=int(body.get("amount", amount_paise)),
            currency=body.get("currency", currency),
        )

    def verify_checkout_signature(self, *, provider_order_id: str, provider_payment_id: str, signature: str) -> bool:
        if not self._key_secret or not signature:
            return False
        msg = f"{provider_order_id}|{provider_payment_id}".encode("utf-8")
        expected = hmac.new(self._key_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature.strip())

    def verify_webhook_signature(self, *, raw_body: bytes, signature: str) -> bool:
        if not self._webhook_secret or not signature:
            return False
        expected = hmac.new(self._webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature.strip())

    def parse_webhook(self, *, raw_body: bytes, headers: dict[str, str]) -> GatewayWebhookParsed:
        data: dict[str, Any] = json.loads(raw_body.decode("utf-8"))
        event_type = str(data.get("event") or "")
        event_id = str(headers.get("x-razorpay-event-id") or data.get("event_id") or "")
        payload = data.get("payload") or {}
        pay_entity = ((payload.get("payment") or {}).get("entity") or {})
        ord_entity = ((payload.get("order") or {}).get("entity") or {})
        ref_entity = ((payload.get("refund") or {}).get("entity") or {})
        notes = pay_entity.get("notes") or ord_entity.get("notes") or ref_entity.get("notes") or {}

        status_map = {
            "payment.captured": "captured",
            "order.paid": "captured",
            "payment.authorized": "authorized",
            "payment.failed": "failed",
            "refund.processed": "refund_processed",
            "refund.failed": "refund_failed",
        }
        status = status_map.get(event_type, "pending")
        amount_paise = pay_entity.get("amount") or ord_entity.get("amount") or ref_entity.get("amount")
        currency = pay_entity.get("currency") or ord_entity.get("currency") or ref_entity.get("currency")
        if not event_id:
            event_id = hashlib.sha256(raw_body).hexdigest()[:32]

        return GatewayWebhookParsed(
            provider_name="razorpay",
            provider_event_id=event_id,
            event_type=event_type,
            provider_order_id=pay_entity.get("order_id") or ord_entity.get("id"),
            provider_payment_id=pay_entity.get("id") or ref_entity.get("payment_id"),
            provider_refund_id=ref_entity.get("id"),
            status=status,
            amount_paise=int(amount_paise) if amount_paise is not None else None,
            currency=str(currency) if currency else None,
            hospital_id=notes.get("hospital_id"),
            payment_id=notes.get("payment_id"),
            sanitized_payload={
                "event": event_type,
                "order_id": pay_entity.get("order_id") or ord_entity.get("id"),
                "payment_id": pay_entity.get("id") or ref_entity.get("payment_id"),
                "refund_id": ref_entity.get("id"),
                "status": status,
            },
        )

    def request_refund(self, *, provider_payment_id: str, amount: Decimal, notes: dict[str, str]) -> GatewayRefundResult:
        self._require_credentials()
        amount_paise = _to_paise(amount)
        try:
            with self._client() as client:
                resp = client.post(
                    f"/payments/{provider_payment_id}/refund",
                    json={"amount": amount_paise, "notes": notes},
                )
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail={"code": "GATEWAY_UNAVAILABLE", "message": "Payment gateway unreachable."}) from exc
        if resp.status_code >= 400:
            raise HTTPException(status_code=502, detail={"code": "GATEWAY_REFUND_FAILED", "message": "Unable to initiate Razorpay refund."})
        body = resp.json()
        raw_st = str(body.get("status", "pending"))
        mapped = "confirmed" if raw_st == "processed" else ("failed" if raw_st == "failed" else "pending_provider")
        return GatewayRefundResult(
            provider_name="razorpay",
            provider_refund_id=str(body["id"]),
            provider_payment_id=provider_payment_id,
            status=mapped,
            raw_status=raw_st,
            amount_paise=int(body.get("amount", amount_paise)),
        )

    def fetch_refund(self, *, provider_refund_id: str) -> GatewayRefundResult:
        self._require_credentials()
        try:
            with self._client() as client:
                resp = client.get(f"/refunds/{provider_refund_id}")
        except httpx.HTTPError as exc:
            raise HTTPException(status_code=503, detail={"code": "GATEWAY_UNAVAILABLE", "message": "Payment gateway unreachable."}) from exc
        if resp.status_code >= 400:
            raise HTTPException(status_code=502, detail={"code": "GATEWAY_FETCH_FAILED", "message": "Unable to fetch Razorpay refund."})
        body = resp.json()
        raw_st = str(body.get("status", "pending"))
        mapped = "confirmed" if raw_st == "processed" else ("failed" if raw_st == "failed" else "pending_provider")
        return GatewayRefundResult(
            provider_name="razorpay",
            provider_refund_id=str(body.get("id", provider_refund_id)),
            provider_payment_id=str(body.get("payment_id", "")),
            status=mapped,
            raw_status=raw_st,
            amount_paise=int(body.get("amount", 0)),
        )

    def fetch_settlements(self, *, count: int = 10) -> list[dict[str, object]]:
        self._require_credentials()
        try:
            with self._client() as client:
                resp = client.get(f"/settlements?count={count}")
        except httpx.HTTPError:
            return []
        if resp.status_code >= 400:
            return []
        return list(resp.json().get("items", []))


def build_payment_provider(settings: Settings, *, transport: httpx.BaseTransport | None = None) -> PaymentProvider:
    if settings.payment_provider == "disabled":
        return DisabledPaymentProvider()
    if settings.payment_provider == "fake_local":
        return FakeLocalPaymentProvider(settings)
    if settings.payment_provider == "razorpay":
        return RazorpayPaymentProvider(settings, transport=transport)
    return DisabledPaymentProvider()
