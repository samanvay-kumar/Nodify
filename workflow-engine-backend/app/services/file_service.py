"""Uploaded files: stored on disk under uploads/{tenant_id}/, one row per file."""

import logging
import re
import uuid
from dataclasses import dataclass
from pathlib import Path, PurePath

from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.logging import log_event
from app.models import File, User

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 10 * 1024 * 1024
_UNSAFE_CHARACTERS = re.compile(r"[^A-Za-z0-9._ -]+")


@dataclass(frozen=True)
class Upload:
    filename: str
    content: bytes


def too_large() -> AppError:
    return AppError(413, "payload_too_large", f"Files are limited to {MAX_UPLOAD_BYTES} bytes")


def safe_filename(name: str) -> str:
    """The base name only, without path separators or control characters."""
    base = PurePath(name.replace("\\", "/")).name
    cleaned = _UNSAFE_CHARACTERS.sub("_", base).strip(" .")
    return cleaned[:200] or "upload"


def save_file(session: Session, upload_dir: Path, user: User, upload: Upload) -> File:
    file_id = uuid.uuid4()
    path = upload_dir / str(user.tenant_id) / str(file_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(upload.content)
    record = File(
        id=file_id,
        tenant_id=user.tenant_id,
        uploaded_by=user.id,
        filename=upload.filename,
        path=str(path),
        size_bytes=len(upload.content),
    )
    session.add(record)
    try:
        session.commit()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    log_event(
        logger,
        logging.INFO,
        "file.uploaded",
        tenant_id=user.tenant_id,
        file_id=file_id,
        size_bytes=record.size_bytes,
    )
    return record


def get_file(session: Session, file_id: uuid.UUID) -> File:
    """RLS limits the lookup to the caller's tenant, so another tenant's id is not found."""
    record = session.get(File, file_id)
    if record is None or not Path(record.path).is_file():
        raise AppError(404, "not_found", "File not found")
    return record
