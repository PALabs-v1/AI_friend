"""Write an upload to a temp file, bounded, leaving nothing behind on failure."""

import tempfile
from pathlib import Path

from fastapi import HTTPException, UploadFile


async def spool_upload(
    upload: UploadFile, *, suffix: str, limit: int, too_large: str
) -> Path:
    """Return the path of the saved upload. The caller owns it and unlinks it.

    A client that disconnects mid-upload raises out of `read` (or cancels the
    request), so the cleanup covers every `BaseException`, not just our own.
    """
    path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as handle:
            path = Path(handle.name)
            total = 0
            while chunk := await upload.read(1024 * 1024):
                total += len(chunk)
                if total > limit:
                    raise HTTPException(status_code=413, detail=too_large)
                handle.write(chunk)
    except BaseException:
        if path is not None:
            path.unlink(missing_ok=True)
        raise
    return path
