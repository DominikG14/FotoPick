"""Import zdjęć: odczyt dat, miniatury, rozpakowywanie ZIP, wykrywanie duplikatów."""

import datetime as dt
import hashlib
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import PurePosixPath, PureWindowsPath

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

from .models import Photo

IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.tif', '.tiff'}
MAX_IMAGE_BYTES = 200 * 1024 * 1024  # ochrona przed "bombami" w ZIP
THUMB_SIZE = (480, 480)

# --- daty -----------------------------------------------------------------

_EXIF_IFD = 0x8769
_EXIF_DATETIME_ORIGINAL = 36867
_EXIF_DATETIME_DIGITIZED = 36868
_EXIF_DATETIME = 306

# YYYY-MM-DD, YYYY_MM_DD, YYYY.MM.DD, YYYYMMDD (np. IMG_20230512_143000, IMG-20230512-WA0001)
_RE_YMD = re.compile(
    r'(?<!\d)((?:19|20)\d{2})([-_. ]?)(0[1-9]|1[0-2])\2(0[1-9]|[12]\d|3[01])'
)
# DD-MM-YYYY, DD.MM.YYYY, DD_MM_YYYY
_RE_DMY = re.compile(
    r'(?<!\d)(0[1-9]|[12]\d|3[01])([-_. ])(0[1-9]|1[0-2])\2((?:19|20)\d{2})(?!\d)'
)


def _valid_date(y, m, d):
    try:
        date = dt.date(int(y), int(m), int(d))
    except ValueError:
        return None
    if date > dt.date.today() + dt.timedelta(days=1):
        return None
    return date


def date_from_filename(name):
    stem = PurePosixPath(name).stem
    for match in _RE_YMD.finditer(stem):
        date = _valid_date(match.group(1), match.group(3), match.group(4))
        if date:
            return date
    for match in _RE_DMY.finditer(stem):
        date = _valid_date(match.group(4), match.group(3), match.group(1))
        if date:
            return date
    return None


def date_from_exif(img):
    try:
        exif = img.getexif()
    except Exception:
        return None
    if not exif:
        return None
    candidates = []
    try:
        sub = exif.get_ifd(_EXIF_IFD)
        candidates += [sub.get(_EXIF_DATETIME_ORIGINAL), sub.get(_EXIF_DATETIME_DIGITIZED)]
    except Exception:
        pass
    candidates.append(exif.get(_EXIF_DATETIME))
    for value in candidates:
        if not value:
            continue
        if isinstance(value, bytes):
            value = value.decode('ascii', 'ignore')
        match = re.match(r'\s*(\d{4})[:\-.](\d{2})[:\-.](\d{2})', str(value))
        if match:
            date = _valid_date(*match.groups())
            if date and date.year > 1900:
                return date
    return None


# --- import ---------------------------------------------------------------

@dataclass
class ImportResult:
    added: list = field(default_factory=list)
    duplicates: list = field(default_factory=list)
    skipped: list = field(default_factory=list)  # (nazwa, powód)

    def merge(self, other):
        self.added += other.added
        self.duplicates += other.duplicates
        self.skipped += other.skipped


def is_image_name(name):
    return PurePosixPath(name.lower()).suffix in IMAGE_EXTENSIONS


def _make_thumbnail(img):
    thumb = ImageOps.exif_transpose(img)
    thumb.thumbnail(THUMB_SIZE)
    if thumb.mode not in ('RGB', 'L'):
        background = Image.new('RGB', thumb.size, (255, 255, 255))
        rgba = thumb.convert('RGBA')
        background.paste(rgba, mask=rgba.split()[-1])
        thumb = background
    buffer = io.BytesIO()
    thumb.save(buffer, format='JPEG', quality=82, optimize=True)
    return buffer.getvalue()


def import_image_bytes(data, original_name, source_zip=''):
    """Zapisuje pojedyncze zdjęcie. Zwraca ImportResult."""
    result = ImportResult()
    original_name = PureWindowsPath(original_name).name.strip() or 'zdjecie.jpg'

    if not is_image_name(original_name):
        result.skipped.append((original_name, 'nieobsługiwany format'))
        return result

    try:
        with Image.open(io.BytesIO(data)) as probe:
            probe.verify()
        img = Image.open(io.BytesIO(data))
        img.load()
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        result.skipped.append((original_name, 'plik uszkodzony lub nie jest obrazem'))
        return result

    taken = date_from_exif(img)
    source = Photo.DATE_EXIF if taken else ''
    if not taken:
        taken = date_from_filename(original_name)
        source = Photo.DATE_FILENAME if taken else ''

    oriented = ImageOps.exif_transpose(img)
    width, height = oriented.size
    try:
        thumb_bytes = _make_thumbnail(img)
    except Exception:
        thumb_bytes = None

    photo = Photo(
        original_name=original_name,
        file_hash=hashlib.sha256(data).hexdigest(),
        file_size=len(data),
        width=width,
        height=height,
        taken_date=taken,
        date_source=source,
        source_zip=source_zip,
        is_new=True,
    )
    photo.image.save(original_name, ContentFile(data), save=False)
    if thumb_bytes:
        stem = PurePosixPath(original_name).stem
        photo.thumbnail.save(f'{stem}_thumb.jpg', ContentFile(thumb_bytes), save=False)
    photo.save()

    same_name = Photo.objects.filter(name_key=photo.name_key)
    if same_name.count() > 1:
        same_name.update(duplicate_pending=True)
        photo.duplicate_pending = True
        result.duplicates.append(photo)
    result.added.append(photo)
    return result


def _zip_member_name(info):
    """Poprawia polskie znaki w nazwach plików z ZIP-ów tworzonych w Windows."""
    name = info.filename
    if info.flag_bits & 0x800:
        return name
    try:
        raw = name.encode('cp437')
    except UnicodeEncodeError:
        return name
    for encoding in ('utf-8', 'cp852', 'cp1250'):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return name


def import_zip(fileobj, zip_name):
    result = ImportResult()
    try:
        archive = zipfile.ZipFile(fileobj)
    except zipfile.BadZipFile:
        result.skipped.append((zip_name, 'uszkodzone archiwum ZIP'))
        return result

    with archive:
        for info in archive.infolist():
            if info.is_dir():
                continue
            name = _zip_member_name(info)
            parts = PurePosixPath(name.replace('\\', '/')).parts
            base = parts[-1] if parts else name
            if '__MACOSX' in parts or base.startswith('._') or base.startswith('.'):
                continue
            if not is_image_name(base):
                result.skipped.append((name, 'nie jest zdjęciem'))
                continue
            if info.file_size > MAX_IMAGE_BYTES:
                result.skipped.append((name, 'plik zbyt duży'))
                continue
            if info.flag_bits & 0x1:
                result.skipped.append((name, 'plik zaszyfrowany'))
                continue
            try:
                data = archive.read(info)
            except Exception:
                result.skipped.append((name, 'nie udało się odczytać'))
                continue
            result.merge(import_image_bytes(data, base, source_zip=zip_name))
    return result


def import_uploaded_file(uploaded):
    name = uploaded.name or ''
    if name.lower().endswith('.zip'):
        return import_zip(uploaded, PureWindowsPath(name).name)
    if uploaded.size and uploaded.size > MAX_IMAGE_BYTES:
        result = ImportResult()
        result.skipped.append((name, 'plik zbyt duży'))
        return result
    return import_image_bytes(uploaded.read(), name)


# --- eksport ZIP ------------------------------------------------------------

def build_zip(photos, fileobj):
    """Zapisuje zdjęcia do ZIP z numeracją i datą w nazwie (wygodne do wywołania)."""
    used = set()
    with zipfile.ZipFile(fileobj, 'w', zipfile.ZIP_STORED) as archive:
        for index, photo in enumerate(photos, start=1):
            date_part = photo.taken_date.isoformat() if photo.taken_date else 'bez-daty'
            arcname = f'{index:03d}_{date_part}_{photo.original_name}'
            while arcname in used:
                arcname = f'{index:03d}_{date_part}_{photo.pk}_{photo.original_name}'
            used.add(arcname)
            try:
                with photo.image.open('rb') as src:
                    archive.writestr(arcname, src.read())
            except (FileNotFoundError, OSError):
                continue
