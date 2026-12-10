"""Local write guard shared by the console and inventory API."""

from fastapi import HTTPException, Request


def local_write(request: Request):
    origin = request.headers.get("origin")
    expected = f"{request.url.scheme}://{request.url.netloc}"
    if request.headers.get("x-anl4-console") != "1" or (origin and origin != expected):
        raise HTTPException(403, "This action requires the local operator console.")
