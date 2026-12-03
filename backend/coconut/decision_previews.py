"""Snapshot local review images into the authenticated artifact store."""
import os
from pathlib import Path
import stat
from io import BytesIO
from uuid import uuid4

MAX_IMAGE_BYTES = 4 * 1024 * 1024


def prepared_image(content):
    """The bytes to store, the size and the extension of a preview image. A WebP photo, which listing and shop sites
    often serve, is stored as a JPEG, so every app shows it, or as a PNG when it has transparency, which a JPEG drops."""
    # Pillow ships with the harness. Decode before pausing for a decision.
    from PIL import Image, UnidentifiedImageError
    formats = ['PNG', 'JPEG', 'WEBP']
    try:
        with Image.open(BytesIO(content), formats=formats) as image:
            width, height = image.size
            if min(width, height) < 1 or max(width, height) > 16000 or width * height > 40_000_000:
                raise ValueError('Keep preview dimensions under 16,000 pixels and 40 megapixels.')
            kind = image.format
            image.verify()
        with Image.open(BytesIO(content), formats=formats) as image:
            image.load()
            if kind == 'WEBP':
                transparent = image.mode in ('RGBA', 'LA', 'PA') or 'transparency' in image.info
                kind = 'PNG' if transparent else 'JPEG'
                output = BytesIO()
                if transparent:
                    image.convert('RGBA').save(output, format='PNG')
                else:
                    image.convert('RGB').save(output, format='JPEG', quality=90)
                content = output.getvalue()
        return content, width, height, 'png' if kind == 'PNG' else 'jpg'
    except (OSError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombError) as error:
        raise ValueError('Use a complete PNG, JPEG or WebP image that can be opened.') from error


def attach_previews(service, decision, payload):
    from .service import ServiceError, digest, encoded, now
    if 'previews' not in payload:
        return
    previews = payload['previews']
    if not isinstance(previews, list) or len(previews) > 6:
        raise ServiceError(400, 'Attach up to six preview images.')
    prepared = []
    total = 0
    for item in previews:
        if not isinstance(item, dict) or not isinstance(item.get('path'), str) or not isinstance(item.get('caption'), str):
            raise ServiceError(400, 'Each preview needs an absolute path and a caption.')
        path, caption = Path(item['path']), item['caption'].strip()
        if not path.is_absolute() or not caption or len(caption) > 160:
            raise ServiceError(400, 'Use an absolute image path and a short caption.')
        try:
            descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(descriptor, 'rb') as source:
                info = os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_IMAGE_BYTES:
                    raise ValueError('Each preview must be a regular image file under 4 MB.')
                content = source.read(MAX_IMAGE_BYTES + 1)
            if len(content) > MAX_IMAGE_BYTES:
                raise ValueError('Keep each image under 4 MB and all previews under 12 MB.')
            # The limits hold for the stored bytes: a converted WebP photo can be larger than its source.
            content, width, height, extension = prepared_image(content)
            total += len(content)
            if len(content) > MAX_IMAGE_BYTES or total > 12 * 1024 * 1024:
                raise ValueError('Keep each image under 4 MB and all previews under 12 MB.')
        except (OSError, ValueError) as error:
            raise ServiceError(400, str(error) if isinstance(error, ValueError) else 'The preview image could not be read.') from error
        artifact_id = str(uuid4())
        prepared.append((dict(artifact_id=artifact_id, caption=caption, width=width, height=height),
            dict(id=artifact_id, bot_id=decision['bot_id'], task_id=decision['task_id'],
                 title=f'preview.{extension}', kind='file', status='ready', preview=caption, url=None,
                 created_at=now(), _hidden=True, _decision_id=decision['id']), content))
    # Validate the whole set before writing any bytes. The caller owns the transaction.
    for _, artifact, content in prepared:
        service._put('artifacts', artifact)
        service.store_artifact_content(artifact['id'], content)
    decision['previews'] = [preview for preview, _, _ in prepared]
    decision['previews_hash'] = digest(encoded(decision['previews'])) if prepared else None
