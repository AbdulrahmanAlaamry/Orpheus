from datetime import datetime
from typing import Literal
from pydantic import BaseModel


class UpdaterStatus(BaseModel):
    current_version: str | None = None
    updating: bool = False
    last_checked_at: datetime | None = None
    last_updated_at: datetime | None = None
    last_result: Literal["never", "up_to_date", "updated", "failed"] = "never"
    last_error: str | None = None
