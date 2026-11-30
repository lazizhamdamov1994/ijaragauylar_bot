"""Ma'lumotlar bazasi modellari (SQLAlchemy 2, PostgreSQL)."""
from __future__ import annotations

import enum
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

JSONType = JSON().with_variant(JSONB(), "postgresql")


class UTCDateTime(TypeDecorator):
    """Vaqt bazada doim UTC da saqlanadi va Python'ga doim "aware" (tz bilan) qaytadi.

    SQLite vaqt mintaqasini saqlamaydi — shu tur bo'lmasa naive/aware aralashib xato beradi.
    PostgreSQL'da ham bir xil ishlaydi.
    """
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        value = value.astimezone(UTC)
        return value.replace(tzinfo=None) if dialect.name == "sqlite" else value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime(), server_default=func.now(), onupdate=func.now()
    )


# ---------- Enumlar (bazada matn sifatida saqlanadi: migratsiya oson) ----------

class PropertyStatus(str, enum.Enum):
    draft = "draft"            # agent to'ldiryapti
    moderation = "moderation"  # admin tasdig'ini kutmoqda
    published = "published"    # sotuvda
    reserved = "reserved"      # zaklat / bron
    sold = "sold"
    archived = "archived"


class PropertyType(str, enum.Enum):
    apartment = "apartment"
    house = "house"
    land = "land"
    commercial = "commercial"


class LeadStage(str, enum.Enum):
    new = "new"
    contacted = "contacted"
    viewing = "viewing"
    negotiation = "negotiation"
    won = "won"
    lost = "lost"


class LeadSource(str, enum.Enum):
    bot = "bot"
    site = "site"
    channel = "channel"
    phone = "phone"
    api = "api"
    other = "other"


class MediaStatus(str, enum.Enum):
    pending = "pending"
    ready = "ready"
    failed = "failed"
    purged = "purged"  # lifecycle bo'yicha o'chirilgan


# ---------- Jadvallar ----------

class Role(str, enum.Enum):
    director = "director"    # rahbar: hamma narsa + topshiriq beradi, barcha KPI
    admin = "admin"          # admin panel to'liq, sozlamalar, xodimlar
    moderator = "moderator"  # e'lon va lidlarni tekshiradi, sozlamalarga kira olmaydi
    agent = "agent"          # rieltor: e'lon qo'shadi, lidlar bilan ishlaydi


class Agent(TimestampMixin, Base):
    """Agentlik xodimi. Huquqlar `role` bo'yicha; is_admin = rahbar/admin/moderator (moderatsiya huquqi)."""
    __tablename__ = "agents"

    id: Mapped[int] = mapped_column(primary_key=True)
    tg_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    full_name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str | None] = mapped_column(String(32))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    role: Mapped[str] = mapped_column(String(16), default=Role.agent.value, server_default=Role.agent.value)
    # Taklif havolasi: xodim t.me/bot?start=staff_<kod> ni bossa, Telegram ID o'zi biriktiriladi
    invite_code: Mapped[str | None] = mapped_column(String(32), unique=True)
    password_hash: Mapped[str | None] = mapped_column(String(255))  # admin panelga kirish
    login: Mapped[str | None] = mapped_column(String(64), unique=True)

    # Oylik KPI maqsadlari
    target_leads: Mapped[int] = mapped_column(Integer, default=0)
    target_viewings: Mapped[int] = mapped_column(Integer, default=0)
    target_deals: Mapped[int] = mapped_column(Integer, default=0)
    target_listings: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # yangi obyekt jalb qilish
    commission_percent: Mapped[float] = mapped_column(Float, default=0)

    last_assigned_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    districts: Mapped[list | None] = mapped_column(JSONType)  # tuman bo'yicha taqsimlash uchun

    def set_role(self, role: str) -> None:
        self.role = role if role in Role.__members__ else Role.agent.value
        self.is_admin = self.role != Role.agent.value

    @property
    def can_panel(self) -> bool:
        """Admin panelga kira oladi (rahbar, admin, moderator)."""
        return self.role in ("director", "admin", "moderator") or self.is_admin

    @property
    def can_manage(self) -> bool:
        """Sozlamalar, xodimlar, API kalitlari (rahbar va admin)."""
        return self.role in ("director", "admin")

    @property
    def is_director(self) -> bool:
        return self.role == "director"


class User(TimestampMixin, Base):
    """Botdan foydalanuvchi mijoz."""
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    tg_id: Mapped[int] = mapped_column(BigInteger, unique=True)
    full_name: Mapped[str | None] = mapped_column(String(160))
    username: Mapped[str | None] = mapped_column(String(64))
    phone: Mapped[str | None] = mapped_column(String(32))
    lang: Mapped[str] = mapped_column(String(2), default="uz")
    is_blocked: Mapped[bool] = mapped_column(Boolean, default=False)  # botni bloklagan


class Property(TimestampMixin, Base):
    __tablename__ = "properties"

    id: Mapped[int] = mapped_column(primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default=PropertyStatus.draft.value)
    deal: Mapped[str] = mapped_column(String(8), default="sale", server_default="sale")  # sale | rent
    prop_type: Mapped[str] = mapped_column(String(16))
    district: Mapped[str] = mapped_column(String(64))
    landmark: Mapped[str | None] = mapped_column(String(160))      # ochiq: mo'ljal
    address_private: Mapped[str | None] = mapped_column(String(255))  # faqat admin
    lat: Mapped[float | None] = mapped_column(Float)
    lng: Mapped[float | None] = mapped_column(Float)

    rooms: Mapped[int | None] = mapped_column(Integer)
    area_m2: Mapped[float | None] = mapped_column(Float)
    land_sotix: Mapped[float | None] = mapped_column(Float)
    floor: Mapped[int | None] = mapped_column(Integer)
    floors_total: Mapped[int | None] = mapped_column(Integer)
    is_new_building: Mapped[bool | None] = mapped_column(Boolean)
    condition: Mapped[str | None] = mapped_column(String(32))  # evro, yaxshi, ta'mir talab, karobka
    price_usd: Mapped[int] = mapped_column(Integer)  # sotuv: umumiy narx; ijara: oylik to'lov
    price_negotiable: Mapped[bool] = mapped_column(Boolean, default=True)
    mortgage: Mapped[bool] = mapped_column(Boolean, default=False)
    furnished: Mapped[bool | None] = mapped_column(Boolean)

    # Ijara shartlari
    deposit_usd: Mapped[int | None] = mapped_column(Integer)
    min_term_months: Mapped[int | None] = mapped_column(Integer)
    utilities_included: Mapped[bool | None] = mapped_column(Boolean)
    pets_allowed: Mapped[bool | None] = mapped_column(Boolean)

    title: Mapped[str] = mapped_column(String(160))
    description: Mapped[str | None] = mapped_column(Text)

    owner_name: Mapped[str | None] = mapped_column(String(120))   # faqat admin
    owner_phone: Mapped[str | None] = mapped_column(String(32))   # faqat admin

    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    agent: Mapped[Agent | None] = relationship(lazy="joined")

    views_count: Mapped[int] = mapped_column(Integer, default=0)
    published_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    sold_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    last_posted_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    post_count: Mapped[int] = mapped_column(Integer, default=0)

    media: Mapped[list[PropertyMedia]] = relationship(
        back_populates="property", order_by="PropertyMedia.position",
        cascade="all, delete-orphan", lazy="selectin",
    )

    __table_args__ = (
        Index("ix_prop_catalog", "status", "deal", "prop_type", "district", "price_usd"),
        Index("ix_prop_status_pub", "status", "published_at"),
        Index("ix_prop_rooms", "rooms"),
    )

    @property
    def cover(self) -> PropertyMedia | None:
        return next((m for m in self.media if m.kind == "photo" and m.status == "ready"), None)

    @property
    def is_public(self) -> bool:
        return self.status in (PropertyStatus.published.value, PropertyStatus.reserved.value)

    @property
    def is_rent(self) -> bool:
        return self.deal == "rent"


class PropertyMedia(Base):
    __tablename__ = "property_media"

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id", ondelete="CASCADE"), index=True)
    property: Mapped[Property] = relationship(back_populates="media")
    kind: Mapped[str] = mapped_column(String(8))  # photo | video
    position: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(10), default=MediaStatus.pending.value)
    src_file_id: Mapped[str | None] = mapped_column(String(255))  # agent yuklagan asl fayl (faqat yuklab olish uchun)
    tg_file_id: Mapped[str | None] = mapped_column(String(255))   # watermarkli nusxa Telegramda — qayta yuborish uchun
    path: Mapped[str | None] = mapped_column(String(255))  # nisbiy yo'l, o'lcham qo'shimchasisiz
    sha256: Mapped[str | None] = mapped_column(String(64), index=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger, default=0)
    width: Mapped[int | None] = mapped_column(Integer)
    height: Mapped[int | None] = mapped_column(Integer)
    duration_sec: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=func.now())

    def url(self, size: str = "md") -> str | None:
        if not self.path:
            return None
        if self.kind == "video":
            return f"/media/{self.path}.mp4" if size == "video" else f"/media/{self.path}_poster.webp"
        return f"/media/{self.path}_{size}.webp"


class Lead(TimestampMixin, Base):
    """CRM: har bir murojaat (xaridor yoki uy sotmoqchi bo'lgan odam)."""
    __tablename__ = "leads"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(8), default="buy")  # buy | sell
    stage: Mapped[str] = mapped_column(String(16), default=LeadStage.new.value, index=True)
    source: Mapped[str] = mapped_column(String(16), default=LeadSource.bot.value)
    name: Mapped[str | None] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(32))
    note: Mapped[str | None] = mapped_column(Text)
    payload: Mapped[dict | None] = mapped_column(JSONType)  # sotuv arizasi tafsilotlari va h.k.

    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id", ondelete="SET NULL"), index=True)
    property: Mapped[Property | None] = relationship(lazy="joined")
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), index=True)
    agent: Mapped[Agent | None] = relationship(lazy="joined")

    deal_amount_usd: Mapped[int | None] = mapped_column(Integer)
    first_contact_at: Mapped[datetime | None] = mapped_column(UTCDateTime())  # javob tezligi KPI
    closed_at: Mapped[datetime | None] = mapped_column(UTCDateTime())

    budget_usd: Mapped[int | None] = mapped_column(Integer)          # mijoz byudjeti (saralash va moslash uchun)
    lost_reason: Mapped[str | None] = mapped_column(String(32))      # rad sababi (tahlil uchun)
    next_action: Mapped[str | None] = mapped_column(String(160))     # keyingi qadam: "ertaga qo'ng'iroq", ...
    next_action_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    next_action_reminded: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    __table_args__ = (Index("ix_lead_agent_created", "agent_id", "created_at"),)


class LeadEvent(Base):
    """Lid tarixi: bosqich o'zgarishi, izoh, qo'ng'iroq — audit va KPI uchun."""
    __tablename__ = "lead_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    type: Mapped[str] = mapped_column(String(24))  # stage | note | call | assign
    text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=func.now())


class Viewing(TimestampMixin, Base):
    """Uyni ko'rsatish uchrashuvi."""
    __tablename__ = "viewings"

    id: Mapped[int] = mapped_column(primary_key=True)
    lead_id: Mapped[int] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id", ondelete="CASCADE"))
    property: Mapped[Property] = relationship(lazy="joined")
    agent_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), index=True)
    scheduled_at: Mapped[datetime] = mapped_column(UTCDateTime(), index=True)
    feedback: Mapped[str | None] = mapped_column(Text)  # mijozning ko'rsatuvdan keyingi fikri
    status: Mapped[str] = mapped_column(String(12), default="planned")  # planned|done|cancelled|no_show
    reminded: Mapped[bool] = mapped_column(Boolean, default=False)


class Task(TimestampMixin, Base):
    """Topshiriq: rahbar xodimga beradi (muddat, ustuvorlik), bot eslatadi, KPI intizomni hisoblaydi."""
    __tablename__ = "tasks"

    id: Mapped[int] = mapped_column(primary_key=True)
    title: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    assignee_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"), index=True)
    assignee: Mapped[Agent | None] = relationship(foreign_keys=[assignee_id], lazy="joined")
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    created_by: Mapped[Agent | None] = relationship(foreign_keys=[created_by_id], lazy="joined")
    lead_id: Mapped[int | None] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"), index=True)
    property_id: Mapped[int | None] = mapped_column(ForeignKey("properties.id", ondelete="SET NULL"))
    due_at: Mapped[datetime | None] = mapped_column(UTCDateTime(), index=True)
    priority: Mapped[str] = mapped_column(String(8), default="normal")   # low | normal | high | urgent
    status: Mapped[str] = mapped_column(String(12), default="open", index=True)  # open | in_progress | done | cancelled
    result: Mapped[str | None] = mapped_column(Text)                     # bajarilganda izoh
    done_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    reminded: Mapped[bool] = mapped_column(Boolean, default=False)       # muddatdan oldin eslatildi
    overdue_notified: Mapped[bool] = mapped_column(Boolean, default=False)

    @property
    def is_open(self) -> bool:
        return self.status in ("open", "in_progress")

    def is_overdue(self, now: datetime) -> bool:
        return self.is_open and self.due_at is not None and self.due_at < now


class Favorite(Base):
    __tablename__ = "favorites"
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id", ondelete="CASCADE"), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=func.now())


class SavedSearch(Base):
    """Mijoz obunasi: mos yangi e'lon chiqsa bot xabar beradi."""
    __tablename__ = "saved_searches"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    params: Mapped[dict] = mapped_column(JSONType)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=func.now())


class ChannelPost(Base):
    __tablename__ = "channel_posts"

    id: Mapped[int] = mapped_column(primary_key=True)
    property_id: Mapped[int] = mapped_column(ForeignKey("properties.id", ondelete="CASCADE"), index=True)
    chat_id: Mapped[str] = mapped_column(String(64))
    message_id: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(8))  # new | repost
    mode: Mapped[str] = mapped_column(String(8), default="caption", server_default="caption")  # caption | text (albomdan keyin)
    media_ids: Mapped[list | None] = mapped_column(JSONType)  # matndan oldingi rasm/video xabarlari (o'chirish uchun)
    slot: Mapped[str] = mapped_column(String(16))  # "2026-11-30 09:00" — bitta slot ikki marta ishlamasligi uchun
    posted_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=func.now())

    __table_args__ = (UniqueConstraint("property_id", "slot", name="uq_post_prop_slot"),)


class Setting(Base):
    """Admin paneldan o'zgartiriladigan sozlamalar. Maxfiylari shifrlangan holda."""
    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)  # JSON matn yoki shifrlangan matn
    is_secret: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=func.now(), onupdate=func.now())


class ApiKey(Base):
    """Tashqi tizimlar uchun API kaliti. Kalitning o'zi saqlanmaydi — faqat SHA-256 xeshi va prefiksi."""
    __tablename__ = "api_keys"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    prefix: Mapped[str] = mapped_column(String(16), unique=True)
    key_hash: Mapped[str] = mapped_column(String(64))
    scopes: Mapped[list] = mapped_column(JSONType)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by_id: Mapped[int | None] = mapped_column(ForeignKey("agents.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=func.now())
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    requests_count: Mapped[int] = mapped_column(BigInteger, default=0)


class Webhook(Base):
    """Hodisa yuz berganda tashqi URL ga imzolangan POST (X-Nihol-Signature: sha256=HMAC)."""
    __tablename__ = "webhooks"

    id: Mapped[int] = mapped_column(primary_key=True)
    url: Mapped[str] = mapped_column(String(500))
    secret: Mapped[str] = mapped_column(String(64))
    events: Mapped[list] = mapped_column(JSONType)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_status: Mapped[int | None] = mapped_column(Integer)
    last_error: Mapped[str | None] = mapped_column(String(255))
    last_sent_at: Mapped[datetime | None] = mapped_column(UTCDateTime())
    fail_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime(), server_default=func.now())


class KV(Base):
    """Kalit-qiymat ombori (muddatli): kesh, rate limit, bir martalik bayroqlar, bot holati (FSM).

    Redis o'rnini bosadi — alohida servis kerak emas. expires_at — epoch soniyalarda (None = muddatsiz).
    """
    __tablename__ = "kv"

    key: Mapped[str] = mapped_column(String(200), primary_key=True)
    value: Mapped[str | None] = mapped_column(Text)
    num: Mapped[int] = mapped_column(BigInteger, default=0)
    expires_at: Mapped[float | None] = mapped_column(Float, index=True)


class Job(Base):
    """Fon vazifalari navbati (media qayta ishlash, Telegram xabarlari, webhooklar)."""
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    queue: Mapped[str] = mapped_column(String(32))
    payload: Mapped[str] = mapped_column(Text)
    available_at: Mapped[float] = mapped_column(Float)  # epoch: shu vaqtdan oldin olinmaydi (qayta urinish)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[float] = mapped_column(Float)

    __table_args__ = (Index("ix_jobs_queue", "queue", "available_at", "id"),)
