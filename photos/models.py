import os

from django.db import models
from django.urls import reverse


class Person(models.Model):
    """Tag osoby, który można przypinać do zdjęć."""

    name = models.CharField('imię / nazwa', max_length=100, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'osoba'
        verbose_name_plural = 'osoby'

    def __str__(self):
        return self.name


class Photo(models.Model):
    DATE_NONE = ''
    DATE_EXIF = 'exif'
    DATE_FILENAME = 'filename'
    DATE_MANUAL = 'manual'
    DATE_SOURCES = [
        (DATE_NONE, 'brak'),
        (DATE_EXIF, 'metadane EXIF'),
        (DATE_FILENAME, 'nazwa pliku'),
        (DATE_MANUAL, 'ręcznie'),
    ]

    image = models.ImageField('zdjęcie', upload_to='photos/%Y/%m/')
    thumbnail = models.ImageField(upload_to='thumbs/%Y/%m/', blank=True)
    original_name = models.CharField('oryginalna nazwa', max_length=255, db_index=True)
    name_key = models.CharField(max_length=255, db_index=True, editable=False)
    file_hash = models.CharField(max_length=64, blank=True, db_index=True)
    file_size = models.PositiveBigIntegerField(default=0)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)

    taken_date = models.DateField('data zdjęcia', null=True, blank=True, db_index=True)
    date_source = models.CharField('źródło daty', max_length=10, choices=DATE_SOURCES, blank=True)

    is_new = models.BooleanField('nowe', default=True, db_index=True)
    duplicate_pending = models.BooleanField('duplikat do rozstrzygnięcia', default=False, db_index=True)
    source_zip = models.CharField('z archiwum', max_length=255, blank=True)
    uploaded_at = models.DateTimeField('dodano', auto_now_add=True)

    persons = models.ManyToManyField(Person, blank=True, related_name='photos', verbose_name='osoby')

    class Meta:
        ordering = ['-taken_date', '-uploaded_at']
        verbose_name = 'zdjęcie'
        verbose_name_plural = 'zdjęcia'

    def __str__(self):
        return self.original_name

    def save(self, *args, **kwargs):
        self.name_key = (self.original_name or '').strip().lower()
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse('photos:photo_detail', args=[self.pk])

    @property
    def thumb_url(self):
        return self.thumbnail.url if self.thumbnail else self.image.url

    def delete_files(self):
        for f in (self.image, self.thumbnail):
            if f and f.name:
                try:
                    f.storage.delete(f.name)
                except OSError:
                    pass

    def delete(self, *args, **kwargs):
        self.delete_files()
        return super().delete(*args, **kwargs)

    @property
    def extension(self):
        return os.path.splitext(self.original_name)[1].lower()


class Album(models.Model):
    """Album działa jak folder — może zawierać podfoldery (np. 2026 → Święta → U babci)."""

    name = models.CharField('nazwa', max_length=150)
    parent = models.ForeignKey(
        'self', null=True, blank=True, on_delete=models.CASCADE,
        related_name='children', verbose_name='folder nadrzędny',
    )
    cover = models.ForeignKey(
        Photo, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='cover_of', verbose_name='okładka',
    )
    photos = models.ManyToManyField(Photo, blank=True, related_name='albums', verbose_name='zdjęcia')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'album'
        verbose_name_plural = 'albumy'

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('photos:album_detail', args=[self.pk])

    def ancestors(self):
        """Lista folderów nadrzędnych od korzenia do rodzica."""
        chain, seen, node = [], {self.pk}, self.parent
        while node and node.pk not in seen:
            seen.add(node.pk)
            chain.append(node)
            node = node.parent
        return chain[::-1]

    @property
    def full_path(self):
        return ' / '.join([a.name for a in self.ancestors()] + [self.name])

    def descendant_ids(self):
        children = {}
        for pk, parent_id in Album.objects.values_list('pk', 'parent_id'):
            children.setdefault(parent_id, []).append(pk)
        out, stack = set(), list(children.get(self.pk, []))
        while stack:
            pk = stack.pop()
            if pk not in out:
                out.add(pk)
                stack.extend(children.get(pk, []))
        return out

    def _cover(self, depth=0):
        if self.cover:
            return self.cover
        photo = self.photos.order_by('-taken_date', '-uploaded_at').first()
        if photo or depth > 10:
            return photo
        for child in self.children.all():
            photo = child._cover(depth + 1)
            if photo:
                return photo
        return None

    @property
    def cover_photo(self):
        if not hasattr(self, '_cover_cache'):
            self._cover_cache = self._cover()
        return self._cover_cache


def album_tree(exclude_ids=()):
    """Wszystkie albumy w kolejności drzewa; każdy ma .depth i .path_str."""
    by_parent = {}
    for album in Album.objects.all():
        by_parent.setdefault(album.parent_id, []).append(album)
    out = []

    def walk(parent_id, depth, prefix):
        for album in sorted(by_parent.get(parent_id, []), key=lambda a: a.name.lower()):
            if album.pk in exclude_ids:
                continue
            album.depth = depth
            album.path = prefix + [album.name]
            album.path_str = ' / '.join(album.path)
            album.indent = ' ' * depth
            out.append(album)
            walk(album.pk, depth + 1, album.path)

    walk(None, 0, [])
    return out


class PrintSet(models.Model):
    """Zdjęcia do wywołania (do masowego pobrania i druku)."""

    STATUS_DRAFT = 'draft'
    STATUS_SENT = 'sent'
    STATUS_DONE = 'done'
    STATUSES = [
        (STATUS_DRAFT, 'w przygotowaniu'),
        (STATUS_SENT, 'wysłane do wywołania'),
        (STATUS_DONE, 'wywołane'),
    ]

    name = models.CharField('nazwa', max_length=150)
    status = models.CharField('status', max_length=10, choices=STATUSES, default=STATUS_DRAFT)
    photos = models.ManyToManyField(Photo, blank=True, related_name='print_sets', verbose_name='zdjęcia')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'do wywołania'
        verbose_name_plural = 'do wywołania'

    def __str__(self):
        return self.name

    def get_absolute_url(self):
        return reverse('photos:printset_detail', args=[self.pk])
