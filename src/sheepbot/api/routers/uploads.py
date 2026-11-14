import asyncio
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request, status

from sheepbot.api import texts
from sheepbot.api.auth import UploadUser
from sheepbot.api.deps import Session
from sheepbot.api.errors import FieldErrors
from sheepbot.api.schemas import UploadParsedOut
from sheepbot.api.trip_form import input_from_parsed
from sheepbot.config import get_settings
from sheepbot.domain.enums import UploadStatus
from sheepbot.excel.parser import parse_trip_workbook
from sheepbot.services import trips

router = APIRouter()


async def _read_body(request: Request, limit: int) -> bytes:
    """The raw request body, refused as soon as it exceeds `limit` bytes."""
    too_big = HTTPException(
        status.HTTP_413_CONTENT_TOO_LARGE,
        texts.FILE_TOO_BIG.format(mb=get_settings().max_upload_mb),
    )
    declared = request.headers.get("Content-Length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise too_big
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > limit:
            raise too_big
    return bytes(data)


@router.post(
    "/uploads/parse",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/octet-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def parse_upload(
    request: Request,
    user: UploadUser,
    session: Session,
    name: Annotated[str, Query(min_length=1, max_length=255)],
) -> UploadParsedOut:
    """Store and parse a trip .xlsx like the bot does; the body is the file itself.

    Returns the trip in the form's shape for review (nothing is saved as a trip), or 422 with the
    parser's row errors. The upload stays pending until `PUT /trips/{number}?upload_id=`.
    """
    if not name.lower().endswith(".xlsx"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, texts.FILE_WRONG_TYPE)
    data = await _read_body(request, get_settings().max_upload_mb * 1024 * 1024)
    if not data:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, texts.FILE_EMPTY)

    upload = await trips.create_upload(session, name, data, user)
    result = await asyncio.to_thread(parse_trip_workbook, data)
    if result.trip is None:
        trips.set_upload_status(upload, UploadStatus.REJECTED)
        await session.commit()
        detail = texts.FILE_REJECTED_TRUNCATED if result.too_many_errors else texts.FILE_REJECTED
        raise FieldErrors(detail, errors=[str(error) for error in result.errors])

    trips.set_upload_status(upload, UploadStatus.PENDING, result.trip.number)
    preview = await trips.build_preview(session, result.trip)
    await session.commit()
    return UploadParsedOut(
        upload_id=upload.id,
        file_name=upload.file_name,
        warnings=preview.warnings,
        input=input_from_parsed(result.trip),
    )
