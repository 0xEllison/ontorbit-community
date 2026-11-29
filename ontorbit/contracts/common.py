import hashlib
import json
from typing import Annotated
from pydantic import BaseModel, ConfigDict, StrictStr, StringConstraints

# Journal/dependency identity, never executable code, a path or a business key.
# Match the existing native ID envelope and preserve the exact submitted value.
OpaqueId = Annotated[StrictStr, StringConstraints(
    strip_whitespace=False, min_length=1, max_length=128, pattern=r'^[^\s\x00-\x1f\x7f-\x9f]+$')]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid")


def fingerprint(value):
    if isinstance(value, BaseModel):
        value = value.model_dump(mode="json")
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(body.encode()).hexdigest()
