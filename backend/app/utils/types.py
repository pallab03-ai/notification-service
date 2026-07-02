"""Common type aliases."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Union
from uuid import UUID as _UUID

UUID = _UUID

ID = Union[int, str, _UUID]

Timestamp = datetime

JSONScalar = Union[str, int, float, bool, None]

JSON = Union[JSONScalar, list[Any], dict[str, Any]]

ResponseType = Any
