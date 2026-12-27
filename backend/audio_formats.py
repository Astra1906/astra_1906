"""Metadata and lightweight container checks for private audio uploads."""

from pathlib import Path


_MIME_BY_EXTENSION: dict[str, frozenset[str]] = {
    ".wav": frozenset({"audio/wav", "audio/x-wav", "audio/wave"}),
    ".mp3": frozenset({"audio/mpeg", "audio/mp3"}),
    ".m4a": frozenset({"audio/mp4", "audio/x-m4a"}),
    ".mp4": frozenset({"audio/mp4"}),
    ".aac": frozenset({"audio/aac", "audio/x-aac"}),
    ".ogg": frozenset({"audio/ogg", "audio/opus"}),
    ".opus": frozenset({"audio/ogg", "audio/opus"}),
    ".webm": frozenset({"audio/webm", "video/webm"}),
    ".flac": frozenset({"audio/flac", "audio/x-flac"}),
    ".aiff": frozenset({"audio/aiff", "audio/x-aiff"}),
    ".aif": frozenset({"audio/aiff", "audio/x-aiff"}),
    ".amr": frozenset({"audio/amr"}),
    ".wma": frozenset({"audio/x-ms-wma", "audio/wma"}),
}

ALLOWED_EXTENSIONS = frozenset(_MIME_BY_EXTENSION)
ALLOWED_AUDIO_TYPES = frozenset(mime for values in _MIME_BY_EXTENSION.values() for mime in values)


def normalized_audio_type(content_type: str | None) -> str:
    """Remove codec parameters while preserving the media type."""
    return (content_type or "").split(";", 1)[0].strip().lower()


def supported_audio_extension(filename: str | None, content_type: str | None) -> str | None:
    """Return an extension only when the name and normalized MIME agree."""
    extension = Path(filename or "").suffix.lower()
    media_type = normalized_audio_type(content_type)
    if extension not in _MIME_BY_EXTENSION or media_type not in _MIME_BY_EXTENSION[extension]:
        return None
    return extension


def has_audio_container_signature(extension: str, header: bytes) -> bool:
    """Reject obviously empty/corrupt uploads before spending an STT request.

    These checks validate container signatures and minimum headers, not full
    decoding. Saaras performs full codec decoding after this privacy-safe gate.
    """
    if len(header) < 8:
        return False
    if extension == ".wav":
        data_at = header.find(b"data", 12)
        return (
            header.startswith(b"RIFF")
            and header[8:12] == b"WAVE"
            and data_at >= 12
            and len(header) >= data_at + 8
            and int.from_bytes(header[data_at + 4:data_at + 8], "little") > 0
        )
    if extension == ".webm":
        cluster_at = header.find(b"\x1f\x43\xb6\x75")
        return header.startswith(b"\x1aE\xdf\xa3") and cluster_at >= 0 and (b"\xa3" in header[cluster_at + 4:] or b"\xa0" in header[cluster_at + 4:])
    if extension in {".m4a", ".mp4"}:
        return header[4:8] == b"ftyp" and b"mdat" in header
    if extension in {".ogg", ".opus"}:
        return header.startswith(b"OggS") and header.count(b"OggS") >= 3
    if extension == ".flac":
        return header.startswith(b"fLaC")
    if extension in {".aiff", ".aif"}:
        return header.startswith(b"FORM") and header[8:12] in {b"AIFF", b"AIFC"}
    if extension == ".amr":
        return header.startswith(b"#!AMR")
    if extension == ".wma":
        return header.startswith(bytes.fromhex("3026b2758e66cf11a6d900aa0062ce6c"))
    if extension == ".mp3":
        return header.startswith(b"ID3") or (header[0] == 0xFF and header[1] & 0xE0 == 0xE0)
    if extension == ".aac":
        return header[0] == 0xFF and header[1] & 0xF6 == 0xF0
    return False


def read_audio_header(path: str) -> bytes:
    with Path(path).open("rb") as audio:
        return audio.read(64 * 1024)

