"""Pydantic schemas for inbound webhook payloads.

Only the fields we actually consume are modelled — additional keys are
allowed (``extra="ignore"``) because both WAHA and Razorpay extend
their payloads across versions.

Parsing happens ONLY after HMAC verification succeeds (see
``app.api.routes.webhooks``). A parse failure on a verified body is
logged and returns 200 so the upstream doesn't enter a retry loop on
an event we can't understand.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class WebhookAck(BaseModel):
    """Boring 200-response body for webhook acknowledgements."""

    ok: Literal[True] = True


# ----------------------------- WAHA -----------------------------


class WAHAMedia(BaseModel):
    """Media descriptor WAHA attaches to ``audio`` / ``voice`` / ``ptt`` / image events.

    All fields optional because WAHA's payload shape drifts across
    editions and sometimes omits ``filename`` or leaves ``mimetype``
    blank.
    """

    model_config = ConfigDict(extra="ignore")

    url: str | None = None
    mimetype: str | None = None
    filename: str | None = None


class WAHALocation(BaseModel):
    """Coordinates + optional name/address from WhatsApp's Share Location.

    WAHA payload shape in the wild is inconsistent — some editions put
    ``latitude``/``longitude`` at the message top level, others nest them
    under a ``location`` subobject, still others emit strings instead of
    floats. ``_coerce_top_or_nested`` below normalises all three.

    The message-level validator (``_extract_location_fields`` in
    ``WAHAMessage``) also lifts these fields up so the handler always
    reads ``message.location.latitude`` / ``.longitude``.
    """

    model_config = ConfigDict(extra="ignore")

    latitude: float
    longitude: float
    name: str | None = None
    address: str | None = None


class WAHAMessage(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    id: str
    # WAHA's JSON uses `from` (a Python keyword). Alias lets us call
    # the field ``sender`` in code.
    sender: str = Field(alias="from")
    body: str = ""
    type: str = "chat"
    # Present on audio/voice/ptt/image events — ``None`` for pure
    # text ``chat`` messages.
    media: WAHAMedia | None = None
    # Present on ``location`` events — ``None`` for everything else.
    # The validator below coerces WAHA's top-level / nested / string-typed
    # coordinate shapes into this single stable subobject.
    location: WAHALocation | None = None

    @model_validator(mode="before")
    @classmethod
    def _derive_type_from_media(cls, data: Any) -> Any:
        """Infer ``type`` when WAHA omits it at payload level.

        WAHA Core WEBJS engine (2026.3.x) sometimes ships payloads
        without a top-level ``type`` field for plain chats (``type``
        lives only inside the nested ``_data`` blob). Default is
        ``"chat"`` when ``media`` is absent; otherwise rely on the
        caller to set a concrete media type.
        """
        if not isinstance(data, dict):
            return data
        if "type" in data and data["type"]:
            return data
        media = data.get("media")
        has_media = bool(data.get("hasMedia")) or media is not None
        inferred = (
            (data.get("_data") or {}).get("type")
            if isinstance(data.get("_data"), dict)
            else None
        )
        data["type"] = inferred or ("media" if has_media else "chat")
        return data

    @model_validator(mode="before")
    @classmethod
    def _coerce_location_fields(cls, data: Any) -> Any:
        """Lift WAHA's location coords into a ``location`` subobject.

        WhatsApp's location-share event arrives in three observed shapes:

        1. Canonical: ``{"type": "location", "location": {"latitude": ..., ...}}``
        2. Top-level coords: ``{"type": "location", "latitude": ..., "longitude": ...}``
        3. String-typed: ``{"type": "location", "latitude": "18.52", ...}``

        Normalise all three into ``message.location = WAHALocation(...)``
        so the handler can rely on one shape. Malformed messages (missing
        coords) fall through and downstream validation surfaces the error.
        """
        if not isinstance(data, dict):
            return data
        if data.get("type") != "location":
            return data
        # If the nested shape is already present + valid, leave it.
        existing = data.get("location")
        if isinstance(existing, dict) and "latitude" in existing:
            return data
        lat = data.get("latitude")
        lng = data.get("longitude")
        if lat is not None and lng is not None:
            try:
                location: dict[str, Any] = {
                    "latitude": float(lat),
                    "longitude": float(lng),
                }
            except (TypeError, ValueError):
                return data  # downstream validation will flag the type mismatch
            if data.get("name"):
                location["name"] = data["name"]
            if data.get("address"):
                location["address"] = data["address"]
            data["location"] = location
        return data


class WAHAData(BaseModel):
    model_config = ConfigDict(extra="ignore")

    message: WAHAMessage


class WAHAMessageEvent(BaseModel):
    """Top-level shape of a WAHA ``message`` webhook event.

    Two wire formats in the wild:

    - Plus/older editions: ``{"event": "message", "data": {"message":
      {...}}}`` — canonical shape documented in phase-3 spec.
    - Core WEBJS 2026.3.x: ``{"event": "message", "payload":
      {... message fields at top level ...}}``.

    A ``mode="before"`` normaliser coerces the Core shape into the
    canonical one so downstream code reads ``event.data.message``
    regardless. The top-level ``event`` value is accepted loosely;
    the handler dispatches on ``message.type``.
    """

    model_config = ConfigDict(extra="ignore")

    event: str
    data: WAHAData

    @model_validator(mode="before")
    @classmethod
    def _coerce_payload_shape(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        # Already canonical — nothing to do.
        if isinstance(data.get("data"), dict):
            return data
        payload = data.get("payload")
        if isinstance(payload, dict):
            data["data"] = {"message": payload}
        return data


# ---------------------------- Razorpay ----------------------------
#
# Razorpay payment-link event shape (per docs):
#   {
#     "entity": "event",
#     "event": "payment_link.paid",
#     "id": "evt_XXX",
#     "payload": {
#       "payment_link": { "entity": { "id", "reference_id", "status", "amount", ... } },
#       "payment":      { "entity": { "id", "status", "amount", ... } }
#     }
#   }


class RazorpayPaymentLinkEntity(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    reference_id: str  # our PLT-xxxxx order id
    status: str
    amount: int  # paise
    currency: str = "INR"


class RazorpayPaymentEntity(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str
    status: str
    amount: int


class _PaymentLinkWrapper(BaseModel):
    model_config = ConfigDict(extra="ignore")

    entity: RazorpayPaymentLinkEntity


class _PaymentWrapper(BaseModel):
    model_config = ConfigDict(extra="ignore")

    entity: RazorpayPaymentEntity


class RazorpayPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    payment_link: _PaymentLinkWrapper
    payment: _PaymentWrapper


class RazorpayPaymentLinkEvent(BaseModel):
    """Top-level shape of a Razorpay webhook event envelope."""

    model_config = ConfigDict(extra="ignore")

    id: str  # event id — used for dedup
    event: str
    payload: RazorpayPayload

    @property
    def payment_link(self) -> RazorpayPaymentLinkEntity:
        return self.payload.payment_link.entity

    @property
    def payment(self) -> RazorpayPaymentEntity:
        return self.payload.payment.entity
