from werkzeug.datastructures import FileStorage

from pixie_web.api_client import Upload


def to_uploads(files: list[FileStorage]) -> list[Upload]:
    """A böngészőből érkező fájlok továbbításra (az üres fájlmezők kimaradnak)."""
    return [
        (f.filename or "image", f.stream, f.mimetype or "application/octet-stream")
        for f in files
        if f.filename
    ]
