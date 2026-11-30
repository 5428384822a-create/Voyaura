"""Date-scoped user evidence and explicit cost coverage. No invented live quotes."""
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

CATEGORIES = ("tickets", "local_transport", "accommodation", "meals", "round_trip")
LABELS = {"tickets": "门票", "local_transport": "市内交通", "accommodation": "住宿", "meals": "餐食", "round_trip": "往返交通", "other": "其他"}
Category = Literal["tickets", "local_transport", "accommodation", "meals", "round_trip", "other"]


class Expense(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    category: Literal["local_transport", "accommodation", "meals", "round_trip", "other"]
    label: str = Field(min_length=1, max_length=100)
    unit_amount_yuan: Decimal | None = Field(default=None, ge=0, le=1000000, decimal_places=2)
    quantity: int = Field(default=1, ge=1, le=1000)
    per_person: bool = False
    basis: Literal["estimate", "user_declared"] = "estimate"
    note: str = Field(default="", max_length=300)


class OpeningInterval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")

    @model_validator(mode="after")
    def distinct(self):
        if self.start == self.end:
            raise ValueError("开放区间起止不能相同；全天开放请明确分段填写。")
        return self


class VenueRule(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    candidate_id: str = Field(min_length=1, max_length=160)
    valid_on: date
    closed: bool = False
    intervals: list[OpeningInterval] = Field(default_factory=list, max_length=8)
    reservation: Literal["unknown", "required", "user_confirmed", "unavailable", "not_required"] = "unknown"
    ticket_price_yuan: Decimal | None = Field(default=None, ge=0, le=100000, decimal_places=2)
    source_url: str | None = Field(default=None, max_length=1000)
    checked_at: datetime
    note: str = Field(default="", max_length=500)

    @model_validator(mode="after")
    def truthful(self):
        if self.closed and self.intervals:
            raise ValueError("闭馆日期不能同时填写开放区间。")
        if self.checked_at.tzinfo is None or self.checked_at > datetime.now(UTC) + timedelta(minutes=5):
            raise ValueError("核对时间必须包含时区且不能在未来。")
        if self.source_url:
            parsed = urlsplit(self.source_url)
            if parsed.scheme not in {"https", "http"} or not parsed.hostname or parsed.username or parsed.password:
                raise ValueError("来源仅支持不带凭证的HTTP/HTTPS链接。")
        return self


def stamp(value):
    parsed = datetime.fromisoformat(value) if isinstance(value, str) else value
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def minutes(value):
    hour, minute = value.split(":")
    return int(hour) * 60 + int(minute)


def rules_for(request, candidate, visit_date):
    return [rule for rule in request.get("venue_rules", [])
            if rule["candidate_id"] == candidate["id"] and str(rule["valid_on"]) == str(visit_date)]


def day_assurance(request, candidate, visit_date):
    """Only explicit matching dates apply. Overnight tails need previous-day evidence."""
    visit = date.fromisoformat(str(visit_date))
    current = rules_for(request, candidate, visit)
    rule = current[0] if current else None
    windows = []
    stale = bool(rule and datetime.now(UTC) - stamp(rule["checked_at"]) > timedelta(days=7))
    closed = bool(rule and rule["closed"] and not stale)
    if rule and not stale and not closed:
        for interval in rule["intervals"]:
            start, end = minutes(interval["start"]), minutes(interval["end"])
            windows.append((start, end if end > start else end + 1440))
    if not closed:
        for previous in rules_for(request, candidate, visit - timedelta(days=1)):
            if previous["closed"] or datetime.now(UTC) - stamp(previous["checked_at"]) > timedelta(days=7):
                continue
            for interval in previous["intervals"]:
                if interval["end"] < interval["start"]:
                    windows.append((0, minutes(interval["end"])))
    source = "user_provided" if rule else "unknown"
    if not windows and not rule:
        # Historical user windows are declared scheduling constraints, not
        # official date verification. Map 'today' windows never become universal.
        if candidate.get("source") == "user_provided" and candidate.get("opening_start"):
            windows = [(minutes(candidate["opening_start"]), minutes(candidate["opening_end"]))]
            source = "user_provided"
        elif candidate.get("opening_date") == str(visit) and candidate.get("opening_start"):
            windows = [(minutes(candidate["opening_start"]), minutes(candidate["opening_end"]))]
            source = "amap_today"
    reservation = rule["reservation"] if rule and not stale else "unknown"
    return {"date": str(visit), "opening_status": "closed" if closed else "stale" if stale else "declared" if windows else "unknown",
            "windows": windows, "reservation_status": reservation, "source": source,
            "evidence": rule, "source_url": rule.get("source_url") if rule else candidate.get("source_url"),
            "disclosure": "人工核对记录，不代表系统已向官方确认或完成预订。" if rule else "地点来源与日期开放/预约分别核对。"}


def cost_summary(request, candidates, days):
    party = request.get("party_size", 1)
    excluded = set(request.get("not_applicable_categories", []))
    by_id = {item["id"]: item for item in candidates}
    lines = []
    for day in days:
        for stop in day["stops"]:
            candidate = by_id[stop["candidate_id"]]
            matching = rules_for(request, candidate, day["date"])
            price = matching[0].get("ticket_price_yuan") if matching else candidate.get("cost_yuan")
            stale = matching and datetime.now(UTC) - stamp(matching[0]["checked_at"]) > timedelta(days=7)
            if stale:
                price = None
            amount = Decimal(str(price)) * party if price is not None else None
            lines.append({"category": "tickets", "label": candidate["name"], "amount_yuan": float(amount) if amount is not None else None,
                          "unit_amount_yuan": float(price) if price is not None else None, "quantity": 1, "per_person": True,
                          "basis": "user_declared" if price is not None else "unknown", "candidate_id": candidate["id"],
                          "source": "user_provided", "note": "每人票价×同行人数；来源未独立核实。"})
    for item in request.get("expenses", []):
        unit = item.get("unit_amount_yuan")
        amount = Decimal(str(unit)) * item["quantity"] * (party if item["per_person"] else 1) if unit is not None else None
        lines.append({**item, "unit_amount_yuan": float(unit) if unit is not None else None,
                      "amount_yuan": float(amount) if amount is not None else None, "source": "user_provided"})
    coverage, missing = [], []
    for category in CATEGORIES:
        relevant = [line for line in lines if line["category"] == category]
        status = "not_applicable" if category in excluded else "missing" if not relevant else "incomplete" if any(line["amount_yuan"] is None for line in relevant) else "declared"
        if status in {"missing", "incomplete"}:
            missing.append(category)
        coverage.append({"category": category, "label": LABELS[category], "status": status,
                         "known_yuan": float(sum((Decimal(str(line["amount_yuan"])) for line in relevant if line["amount_yuan"] is not None), Decimal(0)))})
    total = sum((Decimal(str(line["amount_yuan"])) for line in lines if line["amount_yuan"] is not None), Decimal(0))
    unknowns = sum(line["amount_yuan"] is None for line in lines) + sum(item["status"] == "missing" for item in coverage)
    budget = request.get("budget_yuan")
    state = "not_set" if budget is None else "over_budget" if total > Decimal(str(budget)) else "incomplete" if unknowns else "within_declared"
    return {"currency": "CNY", "party_size": party, "known_total_yuan": float(total.quantize(Decimal("0.01"))),
            "unknown_item_count": unknowns, "missing_categories": missing, "coverage": coverage, "items": lines,
            "budget_status": state, "budget_yuan": budget,
            "remaining_yuan": float(Decimal(str(budget)) - total) if budget is not None and not unknowns else None,
            "disclosure": "按已填写费用计算，估计值和人工输入不代表实时报价；未知项未按免费计算。"}
