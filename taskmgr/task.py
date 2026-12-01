from dataclasses import dataclass, asdict, field
from datetime import datetime


@dataclass
class Task:
    id: int | None = None
    title: str = ""
    description: str = ""
    due_date: str = ""
    due_time: str = ""
    priority: int = 0
    status: str = "pending"
    created_at: str = ""

    def __post_init__(self):
        if not self.created_at:
            self.created_at = datetime.now().isoformat(timespec="seconds")

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_row(cls, row):
        if row is None:
            return None
        data = dict(row)
        return cls(
            id=data.get("id"),
            title=data.get("title", "") or "",
            description=data.get("description", "") or "",
            due_date=data.get("due_date", "") or "",
            due_time=data.get("due_time", "") or "",
            priority=data.get("priority", 0) or 0,
            status=data.get("status", "pending") or "pending",
            created_at=data.get("created_at", "") or "",
        )

    @property
    def is_done(self):
        return self.status == "done"

    def mark_done(self):
        self.status = "done"

    def mark_pending(self):
        self.status = "pending"
