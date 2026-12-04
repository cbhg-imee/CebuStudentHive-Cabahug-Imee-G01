import logging
from contextlib import nullcontext
from functools import lru_cache
from io import BytesIO
from pathlib import PurePosixPath
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings
from django.core.exceptions import RequestDataTooBig, ValidationError
from django.core.files.base import ContentFile
from django.core.files.uploadhandler import FileUploadHandler
from django.db import DEFAULT_DB_ALIAS, DatabaseError, transaction
from django.http import FileResponse, HttpResponse, HttpResponseRedirect, StreamingHttpResponse
from PIL import Image, ImageDraw, ImageOps
from storages.backends.s3 import S3Storage

from .models import User


MAX_PHOTO_BYTES = 2 * 1024 * 1024
MAX_PHOTO_REQUEST_BYTES = 3 * 1024 * 1024
MAX_DIMENSION = 4096
MAX_PIXELS = MAX_DIMENSION ** 2
FORMATS = {"JPEG": ".jpg", "PNG": ".png"}
CONTENT_TYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png"}
STORAGE_ERRORS = (OSError, BotoCoreError, ClientError)
logger = logging.getLogger(__name__)


class PhotoStorageError(Exception):
    pass


class PhotoRequestLimit:
    """Bound the complete photo form before CSRF or multipart parsing."""

    photo_views = {"accounts:profile", "admin:accounts_user_change"}

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.method != "POST" or request.resolver_match.view_name not in self.photo_views:
            return None
        if request.headers.get("Transfer-Encoding"):
            return HttpResponse("Photo forms require a fixed-length request body.", status=400)
        length = request.headers.get("Content-Length")
        if not length:
            return HttpResponse("A Content-Length header is required for this form.", status=411)
        try:
            if not length.isascii() or not length.isdecimal():
                raise ValueError
            length = int(length)
        except ValueError:
            return HttpResponse("Invalid Content-Length header.", status=400)
        limit = MAX_PHOTO_REQUEST_BYTES
        form_limit = settings.DATA_UPLOAD_MAX_MEMORY_SIZE
        if request.content_type != "multipart/form-data" and form_limit is not None:
            limit = min(limit, form_limit)
        if length > limit:
            return HttpResponse("The form body exceeds the request size limit.", status=413)

        # Read only the body exposed by the server. WSGI framing itself is
        # enforced by the HTTP server before Django receives the stream.
        try:
            body = request.read(limit + 1)
        except OSError:
            return HttpResponse("The form body could not be read.", status=400)
        if len(body) > limit:
            return HttpResponse("The form body exceeds the request size limit.", status=413)
        if len(body) != length:
            return HttpResponse("The form body did not match Content-Length.", status=400)

        # Preserve the bounded body for Django's normal CSRF and form parsing.
        request._body = body
        request._stream = BytesIO(body)
        return None


class PhotoUploadLimit(FileUploadHandler):
    """Limit aggregate file bytes before Django buffers or spools them."""

    uploaded = 0

    def receive_data_chunk(self, raw_data, start):
        self.uploaded += len(raw_data)
        if self.uploaded > MAX_PHOTO_BYTES:
            raise RequestDataTooBig("Photo uploads are limited to 2 MiB.")
        return raw_data

    def file_complete(self, file_size):
        return None


class BoundedImageBuffer(BytesIO):
    def write(self, data):
        if self.tell() + len(data) > MAX_PHOTO_BYTES:
            raise ValidationError("The processed photo must be 2 MiB or smaller.")
        return super().write(data)


def normalize_photo(upload):
    if upload.size > MAX_PHOTO_BYTES:
        raise ValidationError("Photo uploads are limited to 2 MiB.")
    try:
        with Image.open(upload, formats=list(FORMATS)) as image:
            width, height = image.size
            if max(width, height) > MAX_DIMENSION or width * height > MAX_PIXELS:
                raise ValidationError("Photos must be at most 4096 × 4096 pixels.")
            if getattr(image, "n_frames", 1) != 1:
                raise ValidationError("Upload a single-frame JPEG or PNG.")
            format_name = image.format
            image.verify()
        upload.seek(0)
        with Image.open(upload, formats=[format_name]) as image:
            ImageOps.exif_transpose(image, in_place=True)
            has_alpha = "A" in image.getbands() or "transparency" in image.info
            mode = "RGBA" if format_name == "PNG" and has_alpha else "RGB"
            with (nullcontext(image) if image.mode == mode else image.convert(mode)) as clean:
                clean.info.clear()
                with BoundedImageBuffer() as output:
                    clean.save(output, format=format_name)
                    return ContentFile(output.getvalue(), name=f"{uuid4().hex}{FORMATS[format_name]}")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise ValidationError("Upload a valid image. Only JPEG and PNG are supported.") from None


def safe_photo_key(name):
    return (
        bool(name) and name.isprintable() and name.startswith("profile_photos/") and "\\" not in name
        and all(part not in {"", ".", ".."} for part in name.split("/"))
    )


def lock_photo(user):
    return User.objects.using(user._state.db or DEFAULT_DB_ALIAS).select_for_update().values_list(
        "profile_photo", flat=True,
    ).get(pk=user.pk)


def store_photo(user):
    photo = user.profile_photo
    if photo:
        try:
            photo.save(photo.name, photo.file, save=False)
        except STORAGE_ERRORS:
            logger.warning("Profile photo write failed.")
            raise PhotoStorageError("The photo could not be saved. Please try again.") from None


def retire_photo_after_commit(user, old_name):
    if old_name == user.profile_photo.name or not safe_photo_key(old_name):
        return
    using = user._state.db or DEFAULT_DB_ALIAS
    storage = user.profile_photo.storage

    def retire():
        try:
            if not User.objects.using(using).filter(profile_photo=old_name).exists():
                storage.delete(old_name)
        except (DatabaseError, *STORAGE_ERRORS):
            logger.warning("Profile photo cleanup could not be completed.")

    transaction.on_commit(retire, using=using)


@lru_cache(maxsize=1)
def placeholder():
    with Image.new("RGB", (64, 64), "#eee7fa") as image, BytesIO() as output:
        draw = ImageDraw.Draw(image)
        draw.ellipse((22, 10, 42, 30), fill="#6d28d9")
        draw.ellipse((12, 34, 52, 72), fill="#6d28d9")
        image.save(output, format="PNG")
        return output.getvalue()


def photo_response(photo, *, head=False):
    content_type = CONTENT_TYPES.get(PurePosixPath(photo.name).suffix.lower()) if safe_photo_key(photo.name) else None
    if head:
        # No body length or Storage redirect is needed for this response.
        return StreamingHttpResponse(
            (), content_type=content_type or "image/png", headers={"Referrer-Policy": "no-referrer"},
        )
    if content_type:
        try:
            # Only the production S3 backend provides expiring downloads.
            if isinstance(photo.storage, S3Storage):
                if photo.storage.exists(photo.name):
                    response = HttpResponseRedirect(photo.url)
                    response.headers["Referrer-Policy"] = "no-referrer"
                    return response
            else:
                return FileResponse(photo.open("rb"), content_type=content_type)
        except FileNotFoundError:
            pass
        except STORAGE_ERRORS:
            logger.warning("Profile photo read failed.")
    return HttpResponse(placeholder(), content_type="image/png")
