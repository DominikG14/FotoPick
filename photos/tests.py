import datetime as dt
import io
import json
import shutil
import tempfile
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from PIL import Image

from .models import Album, Person, Photo, PrintSet
from .services import date_from_filename

TMP_MEDIA = tempfile.mkdtemp(prefix='fotopick-test-')


def make_jpeg(color='red', exif_date=None, size=(64, 48)):
    img = Image.new('RGB', size, color)
    buf = io.BytesIO()
    kwargs = {}
    if exif_date:
        exif = Image.Exif()
        exif.get_ifd(0x8769)[36867] = exif_date
        kwargs['exif'] = exif
    img.save(buf, 'JPEG', **kwargs)
    return buf.getvalue()


class DateParsingTests(TestCase):
    def test_patterns(self):
        cases = {
            'IMG_20230512_143000.jpg': dt.date(2023, 5, 12),
            'IMG-20210101-WA0001.jpg': dt.date(2021, 1, 1),
            'Screenshot_2022-11-30-10-00.png': dt.date(2022, 11, 30),
            'wakacje 12.08.2019.jpg': dt.date(2019, 8, 12),
            'PXL_20240229_101010.jpg': dt.date(2024, 2, 29),
            'DSC_0001.jpg': None,
            '20231345.jpg': None,
        }
        for name, expected in cases.items():
            self.assertEqual(date_from_filename(name), expected, name)


@override_settings(MEDIA_ROOT=TMP_MEDIA)
class FlowTests(TestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP_MEDIA, ignore_errors=True)

    def upload(self, *files):
        return self.client.post(reverse('photos:upload'), {'files': list(files)}, follow=True)

    def test_upload_single_zip_and_duplicates(self):
        self.upload(SimpleUploadedFile('IMG_20230512_1.jpg', make_jpeg()))
        photo = Photo.objects.get()
        self.assertEqual(photo.taken_date, dt.date(2023, 5, 12))
        self.assertEqual(photo.date_source, Photo.DATE_FILENAME)
        self.assertTrue(photo.is_new)
        self.assertTrue(photo.thumbnail)

        # ZIP: EXIF ma pierwszeństwo, polskie znaki, śmieci są pomijane, duplikat nazwy
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w') as z:
            z.writestr('folder/zażółć_2020-01-02.jpg', make_jpeg('blue', exif_date='2019:07:04 10:00:00'))
            z.writestr('folder/IMG_20230512_1.jpg', make_jpeg('green'))
            z.writestr('__MACOSX/._x.jpg', b'junk')
            z.writestr('notes.txt', b'hello')
            z.writestr('broken.jpg', b'not an image')
        resp = self.upload(SimpleUploadedFile('paczka.zip', buf.getvalue(), 'application/zip'))
        self.assertEqual(len(resp.context['result'].added), 2)
        self.assertEqual(Photo.objects.count(), 3)

        exif_photo = Photo.objects.get(original_name='zażółć_2020-01-02.jpg')
        self.assertEqual(exif_photo.taken_date, dt.date(2019, 7, 4))
        self.assertEqual(exif_photo.date_source, Photo.DATE_EXIF)
        self.assertEqual(exif_photo.source_zip, 'paczka.zip')

        dups = Photo.objects.filter(duplicate_pending=True)
        self.assertEqual(dups.count(), 2)
        self.assertContains(self.client.get(reverse('photos:duplicates')), 'IMG_20230512_1.jpg')

        # rozstrzygnięcie: usuwamy nowszy
        first, second = dups.order_by('uploaded_at')
        self.client.post(reverse('photos:resolve_duplicates'), {
            'key': first.name_key, f'decision_{first.pk}': 'keep', f'decision_{second.pk}': 'delete',
        })
        self.assertFalse(Photo.objects.filter(pk=second.pk).exists())
        self.assertFalse(Photo.objects.filter(duplicate_pending=True).exists())

    def test_identical_auto_resolve_and_keep_both(self):
        data = make_jpeg()
        self.upload(SimpleUploadedFile('a.jpg', data))
        self.upload(SimpleUploadedFile('a.jpg', data))
        self.upload(SimpleUploadedFile('b.jpg', make_jpeg('red')))
        self.upload(SimpleUploadedFile('b.jpg', make_jpeg('blue')))
        self.client.post(reverse('photos:auto_resolve_identical'))
        self.assertEqual(Photo.objects.filter(name_key='a.jpg').count(), 1)
        self.assertEqual(Photo.objects.filter(name_key='b.jpg', duplicate_pending=True).count(), 2)
        b1, b2 = Photo.objects.filter(name_key='b.jpg')
        self.client.post(reverse('photos:resolve_duplicates'), {
            'key': 'b.jpg', f'decision_{b1.pk}': 'keep', f'decision_{b2.pk}': 'keep',
        })
        self.assertEqual(Photo.objects.filter(name_key='b.jpg', duplicate_pending=False).count(), 2)

    def test_bulk_actions_filters_albums_printsets(self):
        for i in range(3):
            self.upload(SimpleUploadedFile(f'IMG_2022010{i + 1}.jpg', make_jpeg()))
        ids = list(Photo.objects.values_list('pk', flat=True))
        url = reverse('photos:bulk_action')

        self.client.post(url, {'ids': ids[:2], 'action': 'add_person', 'new_person': 'Ania'})
        self.client.post(url, {'ids': ids[1:], 'action': 'add_person', 'new_person': 'Tomek'})
        ania, tomek = Person.objects.get(name='Ania'), Person.objects.get(name='Tomek')
        resp = self.client.get(reverse('photos:gallery'), {'person': [ania.pk, tomek.pk]})
        self.assertEqual(resp.context['total'], 1)
        resp = self.client.get(reverse('photos:gallery'), {'person': [ania.pk, tomek.pk], 'match': 'any'})
        self.assertEqual(resp.context['total'], 3)
        # „tylko”: zdjęcie 0 ma samą Anię, 1 – Anię i Tomka, 2 – samego Tomka
        resp = self.client.get(reverse('photos:gallery'), {'person': [ania.pk], 'match': 'only'})
        self.assertEqual(resp.context['total'], 1)
        resp = self.client.get(reverse('photos:gallery'), {'person': [ania.pk, tomek.pk], 'match': 'only'})
        self.assertEqual(resp.context['total'], 1)
        resp = self.client.get(reverse('photos:gallery'), {'date_from': '2022-01-02'})
        self.assertEqual(resp.context['total'], 2)

        # dodanie osób zdjęło oznaczenie „nowe”; przywróć je, żeby sprawdzić „przejrzane”
        self.assertFalse(Photo.objects.filter(is_new=True).exists())
        Photo.objects.update(is_new=True)
        self.client.post(url, {'ids': ids[:1], 'action': 'seen'})
        self.assertEqual(self.client.get(reverse('photos:new_photos')).context['total'], 2)
        self.client.post(reverse('photos:mark_all_seen'))
        self.assertFalse(Photo.objects.filter(is_new=True).exists())

        self.client.post(url, {'ids': ids, 'action': 'set_date', 'date': '2000-02-03'})
        self.assertEqual(Photo.objects.filter(taken_date=dt.date(2000, 2, 3), date_source='manual').count(), 3)

        self.client.post(url, {'ids': ids, 'action': 'add_album', 'new_album': 'Rodzina'})
        album = Album.objects.get()
        self.assertEqual(album.photos.count(), 3)
        self.client.post(reverse('photos:set_album_cover', args=[album.pk, ids[2]]))
        album.refresh_from_db()
        self.assertEqual(album.cover_id, ids[2])
        self.assertContains(self.client.get(reverse('photos:albums')), 'Rodzina')

        self.client.post(url, {'ids': ids, 'action': 'add_printset', 'new_printset': 'Druk 10x15'})
        ps = PrintSet.objects.get()
        resp = self.client.get(reverse('photos:printset_download', args=[ps.pk]))
        self.assertEqual(resp['Content-Type'], 'application/zip')
        names = zipfile.ZipFile(io.BytesIO(b''.join(resp.streaming_content))).namelist()
        self.assertEqual(len(names), 3)
        self.assertTrue(names[0].startswith('001_2000-02-03_'))
        self.assertEqual(self.client.get(reverse('photos:printset_print', args=[ps.pk])).status_code, 200)

        self.client.post(url, {'ids': ids[:1], 'action': 'delete'})
        self.assertEqual(Photo.objects.count(), 2)

    def test_photo_detail_edit(self):
        self.upload(SimpleUploadedFile('x.jpg', make_jpeg()))
        photo = Photo.objects.get()
        person = Person.objects.create(name='Ola')
        album = Album.objects.create(name='A')
        api = reverse('photos:api_photo_update', args=[photo.pk])

        def post(payload):
            return self.client.post(api, json.dumps(payload), content_type='application/json')

        self.assertEqual(post({'kind': 'date', 'date': '2015-06-07'}).status_code, 200)
        self.assertEqual(post({'kind': 'persons', 'op': 'add', 'id': person.pk}).json()['persons'][0]['name'], 'Ola')
        post({'kind': 'albums', 'op': 'add', 'id': album.pk})
        data = post({'kind': 'persons', 'new_name': 'Kuba'}).json()
        self.assertEqual(data['created']['name'], 'Kuba')
        self.assertEqual([p['name'] for p in data['persons']], ['Kuba', 'Ola'])
        data = post({'kind': 'albums', 'new_name': 'Pod', 'parent': album.pk}).json()
        self.assertEqual(data['created']['path'], 'A / Pod')
        post({'kind': 'printsets', 'new_name': 'Druk'})
        post({'kind': 'persons', 'op': 'remove', 'id': person.pk})
        self.assertEqual(post({'kind': 'date', 'date': 'zła'}).status_code, 400)
        self.assertEqual(post({'kind': 'nieznane'}).status_code, 400)

        photo.refresh_from_db()
        self.assertEqual(photo.taken_date, dt.date(2015, 6, 7))
        self.assertEqual(photo.date_source, Photo.DATE_MANUAL)
        self.assertEqual([p.name for p in photo.persons.all()], ['Kuba'])
        self.assertEqual(photo.albums.count(), 2)
        self.assertEqual(photo.print_sets.get().name, 'Druk')
        self.assertEqual(self.client.get(reverse('photos:api_photo', args=[photo.pk])).json()['id'], photo.pk)
        self.assertEqual(self.client.get(photo.get_absolute_url()).status_code, 200)
        for name in ['gallery', 'new_photos', 'duplicates', 'persons', 'albums', 'printsets', 'upload']:
            self.assertEqual(self.client.get(reverse(f'photos:{name}')).status_code, 200, name)
        self.assertEqual(self.client.get(reverse('photos:album_detail', args=[album.pk])).status_code, 200)


    def test_size_and_dimension_filters_and_picker_action(self):
        self.upload(SimpleUploadedFile('wide.jpg', make_jpeg(size=(400, 100))))
        self.upload(SimpleUploadedFile('tall.jpg', make_jpeg(size=(100, 400))))
        self.upload(SimpleUploadedFile('sq.jpg', make_jpeg(size=(50, 50))))
        g = lambda **kw: self.client.get(reverse('photos:gallery'), kw).context['total']
        self.assertEqual(g(orientation='landscape'), 1)
        self.assertEqual(g(orientation='portrait'), 1)
        self.assertEqual(g(orientation='square'), 1)
        self.assertEqual(g(width_min=300), 1)
        self.assertEqual(g(height_min=100), 2)
        self.assertEqual(g(size_min=5), 0)
        self.assertEqual(g(size_max=5), 3)

        # przycisk z okna wyboru: picker_action ma pierwszeństwo przed pustym polem
        ids = list(Photo.objects.values_list('pk', flat=True))
        self.client.post(reverse('photos:bulk_action'), {
            'ids': ids, 'picker_action': 'add_printset', 'new_printset': 'Do druku',
        })
        self.assertEqual(PrintSet.objects.get().photos.count(), 3)


@override_settings(MEDIA_ROOT=TMP_MEDIA)
class AlbumFolderTests(TestCase):
    def test_nested_albums(self):
        year = Album.objects.create(name='2026')
        resp = self.client.post(reverse('photos:album_detail', args=[year.pk]), {'form': 'child', 'name': 'Święta'})
        swieta = Album.objects.get(name='Święta')
        self.assertEqual(swieta.parent, year)
        babcia = Album.objects.create(name='U babci', parent=swieta)
        self.assertEqual(babcia.full_path, '2026 / Święta / U babci')

        # lista główna pokazuje tylko foldery najwyższego poziomu
        resp = self.client.get(reverse('photos:albums'))
        self.assertEqual([a.name for a in resp.context['folders']], ['2026'])
        resp = self.client.get(reverse('photos:album_detail', args=[babcia.pk]))
        self.assertContains(resp, 'Święta')  # okruszki

        # nie można przenieść folderu do własnego podfolderu
        resp = self.client.post(reverse('photos:album_detail', args=[year.pk]),
                                {'form': 'edit', 'name': '2026', 'parent': babcia.pk})
        self.assertEqual(resp.status_code, 200)
        year.refresh_from_db()
        self.assertIsNone(year.parent)

        # nowy podfolder z paska akcji masowych na stronie albumu
        self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile('p.jpg', make_jpeg())]})
        photo = Photo.objects.get()
        self.client.post(reverse('photos:bulk_action'), {
            'ids': [photo.pk], 'action': 'add_album', 'new_album': 'U nas', 'new_album_parent': swieta.pk,
        })
        u_nas = Album.objects.get(name='U nas')
        self.assertEqual(u_nas.parent, swieta)
        self.assertEqual(year.cover_photo, photo)  # okładka z podfolderu

        # usunięcie folderu usuwa też foldery w środku
        photos_before = Photo.objects.count()
        self.client.post(reverse('photos:album_delete', args=[swieta.pk]))
        # foldery w środku znikają razem z albumem, zdjęcia zostają
        self.assertFalse(Album.objects.filter(pk__in=[swieta.pk, babcia.pk]).exists())
        self.assertTrue(Album.objects.filter(pk=year.pk).exists())
        self.assertEqual(Photo.objects.count(), photos_before)

    def test_gallery_status_icons_and_filter_panel(self):
        resp = self.client.get(reverse('photos:gallery'))
        self.assertContains(resp, 'Dodaj filtr')
        self.assertNotContains(resp, 'status-chip')
        self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile('a.jpg', make_jpeg())]})
        self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile('a.jpg', make_jpeg('blue'))]})
        resp = self.client.get(reverse('photos:gallery'))
        self.assertContains(resp, 'status-chip is-new')
        self.assertContains(resp, 'status-chip is-dup')

    def test_whole_album_view_context_navigation_and_add_photos(self):
        for name in ['a.jpg', 'b.jpg', 'c.jpg']:
            self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile(name, make_jpeg())]})
        a, b, c = Photo.objects.order_by('original_name')
        root = Album.objects.create(name='2026')
        child = Album.objects.create(name='Święta', parent=root)
        root.photos.add(a)
        child.photos.add(b, c)

        url = reverse('photos:album_detail', args=[root.pk])
        self.assertEqual(self.client.get(url).context['total'], 1)          # tylko ten folder
        resp = self.client.get(url, {'all': '1'})                             # cały album
        self.assertEqual(resp.context['total'], 3)
        self.assertEqual(resp.context['detail_ctx'], f'albumall:{root.pk}')

        # szczegóły w kontekście folderu: nawigacja tylko po zdjęciach z tego folderu
        resp = self.client.get(b.get_absolute_url(), {'ctx': f'album:{child.pk}'})
        self.assertEqual(resp.context['count'], 2)
        self.assertEqual(resp.context['owner_album'], child)
        self.assertNotIn(a.pk, [resp.context['prev_id'], resp.context['next_id']])
        b.refresh_from_db()
        self.assertFalse(b.is_new)  # otwarcie szczegółów = przejrzane
        # nieprawidłowy kontekst → cała biblioteka
        self.assertEqual(self.client.get(b.get_absolute_url(), {'ctx': 'album:999'}).context['count'], 3)

        # okno „Dodaj zdjęcia”: lista z oznaczeniem już dodanych
        data = self.client.get(reverse('photos:api_photos'), {'in_album': child.pk}).json()
        present = {p['id'] for p in data['photos'] if p['present']}
        self.assertEqual(present, {b.pk, c.pk})
        self.assertEqual(data['total'], 3)

        # do wywołania: cały album (z folderami)
        ps = PrintSet.objects.create(name='Druk')
        self.client.post(reverse('photos:printset_add_album', args=[ps.pk]), {'album': root.pk})
        self.assertEqual(ps.photos.count(), 3)
        resp = self.client.get(reverse('photos:printset_detail', args=[ps.pk]))
        self.assertContains(resp, 'data-printset-album')
        self.assertNotContains(resp, 'data-tab="album"')
        self.assertEqual(resp.context['detail_ctx'], f'printset:{ps.pk}')

    def test_folder_card_edit_redirects_back_and_person_filter_chips(self):
        root = Album.objects.create(name='2026')
        child = Album.objects.create(name='Swieta', parent=root)
        other = Album.objects.create(name='Inne')
        resp = self.client.post(reverse('photos:album_detail', args=[child.pk]), {
            'form': 'edit', 'name': 'Święta', 'parent': other.pk, 'description': '',
            'next': reverse('photos:album_detail', args=[root.pk]),
        })
        self.assertRedirects(resp, reverse('photos:album_detail', args=[root.pk]))
        child.refresh_from_db()
        self.assertEqual((child.name, child.parent), ('Święta', other))
        self.assertContains(self.client.get(reverse('photos:albums')), 'data-folder-edit')

        ania = Person.objects.create(name='Ania')
        resp = self.client.get(reverse('photos:gallery'), {'person': ania.pk})
        self.assertEqual(list(resp.context['selected_person_objs']), [ania])
        self.assertContains(resp, 'data-unpick-person')
        self.assertContains(resp, 'Od najstarszych')

    def test_bulk_many_persons_and_lightbox_delete(self):
        for name in ['a.jpg', 'b.jpg']:
            self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile(name, make_jpeg())]})
        a, b = Photo.objects.order_by('original_name')
        ania = Person.objects.create(name='Ania')
        bartek = Person.objects.create(name='Bartek')
        other = Photo.objects.create(original_name='x.jpg', name_key='x.jpg', is_new=True)
        # kilka osób naraz, w tym nowa
        self.client.post(reverse('photos:bulk_action'), {
            'ids': [a.pk, b.pk], 'picker_action': 'add_person',
            'person': ['', ania.pk, bartek.pk], 'new_person': ['', 'Celina'],
        })
        for p in (a, b):
            self.assertEqual(set(p.persons.values_list('name', flat=True)), {'Ania', 'Bartek', 'Celina'})
        # edycja masowa zdejmuje oznaczenie „nowe” tylko z zaznaczonych zdjęć
        self.assertFalse(Photo.objects.filter(pk__in=[a.pk, b.pk], is_new=True).exists())
        self.assertTrue(Photo.objects.get(pk=other.pk).is_new)
        other.delete()
        # usunięcie kilku osób naraz
        self.client.post(reverse('photos:bulk_action'), {
            'ids': [a.pk], 'picker_action': 'remove_person', 'person': [ania.pk, bartek.pk],
        })
        self.assertEqual(list(a.persons.values_list('name', flat=True)), ['Celina'])
        # usuwanie z podglądu pełnoekranowego
        self.assertContains(self.client.get(reverse('photos:gallery')), 'lb-delete')
        resp = self.client.post(reverse('photos:api_photo_delete', args=[b.pk]))
        self.assertEqual(resp.json(), {'ok': True})
        self.assertFalse(Photo.objects.filter(pk=b.pk).exists())
        self.assertEqual(self.client.get(reverse('photos:api_photo_delete', args=[a.pk])).status_code, 405)

    def test_bulk_add_and_remove_many_kinds_at_once(self):
        for name in ['a.jpg', 'b.jpg']:
            self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile(name, make_jpeg())]})
        a, b = Photo.objects.order_by('original_name')
        ania = Person.objects.create(name='Ania')
        year = Album.objects.create(name='2026')
        prints = PrintSet.objects.create(name='Wakacje 10x15')
        url = reverse('photos:bulk_action')
        # osoby + albumy (istniejący, nowy w nim i nowy w nowym) + do wywołania – jednym zapisem
        self.client.post(url, {
            'ids': [a.pk, b.pk], 'picker_action': 'add_many',
            'person': ['', ania.pk], 'new_person': ['', 'Bartek'],
            'album': ['', year.pk],
            'new_album': ['', 'Święta', 'Wigilia'], 'new_album_parent': ['', year.pk, 'new:Święta'],
            'printset': ['', prints.pk], 'new_printset': ['', 'Na ścianę'],
        })
        swieta = Album.objects.get(name='Święta')
        wigilia = Album.objects.get(name='Wigilia')
        self.assertEqual((swieta.parent, wigilia.parent), (year, swieta))
        for p in (a, b):
            self.assertEqual(set(p.persons.values_list('name', flat=True)), {'Ania', 'Bartek'})
            self.assertEqual(set(p.albums.all()), {year, swieta, wigilia})
            self.assertEqual(set(p.print_sets.values_list('name', flat=True)), {'Wakacje 10x15', 'Na ścianę'})
            self.assertFalse(Photo.objects.get(pk=p.pk).is_new)
        # usuwanie kilku rzeczy naraz (nowe nazwy przy usuwaniu są ignorowane)
        year.cover = a
        year.save()
        self.client.post(url, {
            'ids': [a.pk], 'picker_action': 'remove_many',
            'person': [ania.pk], 'album': [year.pk], 'printset': [prints.pk], 'new_person': ['Nikt'],
        })
        self.assertEqual(list(a.persons.values_list('name', flat=True)), ['Bartek'])
        self.assertEqual(set(a.albums.all()), {swieta, wigilia})
        self.assertEqual(list(a.print_sets.values_list('name', flat=True)), ['Na ścianę'])
        self.assertFalse(Person.objects.filter(name='Nikt').exists())
        year.refresh_from_db()
        self.assertIsNone(year.cover)
        self.assertEqual(set(b.albums.all()), {year, swieta, wigilia})

    def test_upload_to_existing_or_new_album(self):
        root = Album.objects.create(name='2026')
        # do istniejącego albumu
        self.client.post(reverse('photos:upload'),
                         {'files': [SimpleUploadedFile('a.jpg', make_jpeg())], 'album': root.pk})
        self.assertEqual(list(root.photos.values_list('original_name', flat=True)), ['a.jpg'])
        # do nowego albumu w folderze 2026
        resp = self.client.post(reverse('photos:upload'), {
            'files': [SimpleUploadedFile('b.jpg', make_jpeg())],
            'new_album': 'Święta', 'new_album_parent': root.pk,
        })
        new = Album.objects.get(name='Święta')
        self.assertEqual(new.parent, root)
        self.assertEqual(list(new.photos.values_list('original_name', flat=True)), ['b.jpg'])
        self.assertContains(resp, 'do albumu „Święta”')
        # bez albumu
        self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile('c.jpg', make_jpeg())]})
        self.assertFalse(Photo.objects.get(original_name='c.jpg').albums.exists())
        # wstępny wybór albumu z linku
        resp = self.client.get(reverse('photos:upload'), {'album': root.pk})
        self.assertEqual(resp.context['preselected_album'], root)

    def test_exclude_person_filter(self):
        for name in ['a.jpg', 'b.jpg', 'c.jpg']:
            self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile(name, make_jpeg())]})
        a, b, c = Photo.objects.order_by('original_name')
        ania = Person.objects.create(name='Ania')
        bartek = Person.objects.create(name='Bartek')
        a.persons.add(ania)
        b.persons.add(ania, bartek)
        # „Bez osób”: Bartka ma nie być → a i c (c nie ma nikogo)
        resp = self.client.get(reverse('photos:gallery'), {'exclude_person': bartek.pk})
        self.assertEqual({p.pk for p in resp.context['page'].object_list}, {a.pk, c.pk})
        self.assertEqual(list(resp.context['excluded_person_objs']), [bartek])
        self.assertContains(resp, 'rel-excluded')
        # łączy się z „Osoby”: Ania jest, Bartka nie ma → tylko a
        resp = self.client.get(reverse('photos:gallery'), {'person': ania.pk, 'exclude_person': bartek.pk})
        self.assertEqual([p.pk for p in resp.context['page'].object_list], [a.pk])
        # wykluczenie „ktokolwiek” (domyślne): bez Ani i bez Bartka → tylko c
        resp = self.client.get(reverse('photos:gallery'), {'exclude_person': [ania.pk, bartek.pk]})
        self.assertEqual([p.pk for p in resp.context['page'].object_list], [c.pk])
        # wykluczenie „wszyscy”: ukryj tylko zdjęcia z Anią i Bartkiem razem → a i c
        resp = self.client.get(reverse('photos:gallery'),
                               {'exclude_person': [ania.pk, bartek.pk], 'exclude_match': 'all'})
        self.assertEqual({p.pk for p in resp.context['page'].object_list}, {a.pk, c.pk})
        # „bez oznaczonych osób” zniknęło; zaawansowane filtry są zwinięte
        self.assertNotContains(resp, 'no_person')
        self.assertContains(resp, 'fo-advanced-toggle')
        self.assertContains(resp, 'name="exclude_match"')

    def test_cover_choice_remove_from_album_and_folder_tiles(self):
        for name in ['a.jpg', 'b.jpg']:
            self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile(name, make_jpeg())]})
        a, b = Photo.objects.order_by('original_name')
        root = Album.objects.create(name='2026')
        child = Album.objects.create(name='Święta', parent=root)
        root.photos.add(a)
        child.photos.add(b)

        # okładka wybrana ręcznie w oknie edycji (także zdjęcie z folderu w środku)
        tree = self.client.get(reverse('photos:api_photos'), {'in_tree': root.pk}).json()
        self.assertEqual({p['id'] for p in tree['photos']}, {a.pk, b.pk})
        self.client.post(reverse('photos:album_detail', args=[root.pk]),
                         {'form': 'edit', 'name': '2026', 'parent': '', 'cover': b.pk})
        root.refresh_from_db()
        self.assertEqual(root.cover, b)
        self.client.post(reverse('photos:album_detail', args=[root.pk]),
                         {'form': 'edit', 'name': '2026', 'parent': '', 'cover': ''})
        root.refresh_from_db()
        self.assertIsNone(root.cover)

        # foldery w tej samej siatce co zdjęcia
        resp = self.client.get(reverse('photos:album_detail', args=[root.pk]))
        self.assertContains(resp, 'folder-tile')
        self.assertContains(resp, 'Usuń z albumu')
        # w widoku „Cały album” foldery się nie wyświetlają
        resp = self.client.get(reverse('photos:album_detail', args=[root.pk]), {'all': '1'})
        self.assertNotContains(resp, 'folder-tile')

        # „Usuń z albumu” w widoku „Cały album” usuwa też z folderów w środku
        self.client.post(reverse('photos:bulk_action'), {
            'ids': [a.pk, b.pk], 'action': 'remove_album', 'album': root.pk, 'album_scope': 'all',
        })
        self.assertFalse(root.photos.exists())
        self.assertFalse(child.photos.exists())

    def test_album_filter_with_subfolders(self):
        for name in ['a.jpg', 'b.jpg', 'c.jpg']:
            self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile(name, make_jpeg())]})
        a, b, c = Photo.objects.order_by('original_name')
        trips = Album.objects.create(name='Wyjazdy')
        sea = Album.objects.create(name='Morze', parent=trips)
        family = Album.objects.create(name='Rodzina')
        trips.photos.add(a)
        sea.photos.add(b)          # w podfolderze – też pasuje do „Wyjazdy”
        family.photos.add(b, c)
        url = reverse('photos:gallery')
        resp = self.client.get(url, {'album': trips.pk})
        self.assertEqual({p.pk for p in resp.context['page'].object_list}, {a.pk, b.pk})
        self.assertTrue(resp.context['albums_active'])
        self.assertContains(resp, 'Wyjazdy')
        self.assertContains(resp, 'data-pick-kind="albums"')
        # którykolwiek (domyślnie) i wszystkie
        resp = self.client.get(url, {'album': [trips.pk, family.pk]})
        self.assertEqual({p.pk for p in resp.context['page'].object_list}, {a.pk, b.pk, c.pk})
        resp = self.client.get(url, {'album': [trips.pk, family.pk], 'album_match': 'all'})
        self.assertEqual([p.pk for p in resp.context['page'].object_list], [b.pk])
        # katalog okna wyboru zna folder nadrzędny (okno przeglądania folderów)
        sea_item = next(x for x in resp.context['picker_catalog']['albums'] if x['id'] == sea.pk)
        self.assertEqual(sea_item['parent'], trips.pk)

    def test_specific_years_months_days_filter(self):
        for name in ['a.jpg', 'b.jpg', 'c.jpg', 'd.jpg']:
            self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile(name, make_jpeg())]})
        a, b, c, d = Photo.objects.order_by('original_name')
        Photo.objects.filter(pk=a.pk).update(taken_date=dt.date(2021, 7, 4))
        Photo.objects.filter(pk=b.pk).update(taken_date=dt.date(2022, 7, 15))
        Photo.objects.filter(pk=c.pk).update(taken_date=dt.date(2022, 12, 4))
        url = reverse('photos:gallery')
        ids = lambda r: {p.pk for p in r.context['page'].object_list}
        self.assertEqual(ids(self.client.get(url, {'year': 2022})), {b.pk, c.pk})
        # kilka lat naraz
        self.assertEqual(ids(self.client.get(url, {'year': [2021, 2022]})), {a.pk, b.pk, c.pk})
        # miesiąc z dowolnego roku
        self.assertEqual(ids(self.client.get(url, {'month': 7})), {a.pk, b.pk})
        # kilka dni; łączenie z rokiem i miesiącem
        self.assertEqual(ids(self.client.get(url, {'day': [4, 15]})), {a.pk, b.pk, c.pk})
        self.assertEqual(ids(self.client.get(url, {'day': 4, 'year': 2022})), {c.pk})
        resp = self.client.get(url, {'month': [7, 12], 'year': 2022, 'day': 15})
        self.assertEqual(ids(resp), {b.pk})
        self.assertTrue(resp.context['when_active'])
        self.assertFalse(resp.context['dates_active'])
        self.assertEqual([y['value'] for y in resp.context['year_options']], [2022, 2021])
        self.assertContains(resp, 'name="year" value="2022" checked')
        self.assertContains(resp, 'Zakres dat')
        self.assertContains(resp, 'Dzień, miesiąc, rok')

    def test_album_delete_only_moves_subfolders_up(self):
        top = Album.objects.create(name='Rok')
        mid = Album.objects.create(name='Wakacje', parent=top)
        sub = Album.objects.create(name='Morze', parent=mid)
        deeper = Album.objects.create(name='Plaża', parent=sub)
        resp = self.client.post(reverse('photos:album_delete', args=[mid.pk]), {'mode': 'only'})
        self.assertRedirects(resp, top.get_absolute_url())
        self.assertFalse(Album.objects.filter(pk=mid.pk).exists())
        sub.refresh_from_db()
        deeper.refresh_from_db()
        self.assertEqual(sub.parent_id, top.pk)       # przeszedł poziom wyżej
        self.assertEqual(deeper.parent_id, sub.pk)    # reszta drzewa bez zmian
        # album na poziomie głównym: foldery w środku trafiają na poziom główny
        self.client.post(reverse('photos:album_delete', args=[top.pk]), {'mode': 'only'})
        sub.refresh_from_db()
        self.assertIsNone(sub.parent_id)
        # strona albumu ma okno wyboru folderu zamiast listy rozwijanej
        resp = self.client.get(sub.get_absolute_url())
        self.assertContains(resp, 'data-folder-field')
        self.assertContains(resp, 'id="folder-browser"')
        self.assertContains(resp, 'id="album-delete"')
        self.assertNotContains(resp, '<select name="parent"')

    def test_bulk_move_between_albums(self):
        for name in ['a.jpg', 'b.jpg', 'c.jpg']:
            self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile(name, make_jpeg())]})
        a, b, c = Photo.objects.order_by('original_name')
        trips = Album.objects.create(name='Wyjazdy')
        sea = Album.objects.create(name='Morze', parent=trips)
        family = Album.objects.create(name='Rodzina')
        other = Album.objects.create(name='Inne')
        trips.photos.add(a, b, c)
        sea.photos.add(a)
        family.photos.add(a, b)
        trips.cover = a
        trips.save()
        url = reverse('photos:bulk_action')
        # z widoku albumu: tylko z tego albumu, inne albumy bez zmian
        resp = self.client.post(url, {'ids': [a.pk, b.pk], 'picker_action': 'move_album',
                                      'move_to': other.pk, 'move_from': trips.pk})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(set(trips.photos.all()), {c})
        self.assertEqual(set(other.photos.all()), {a, b})
        self.assertEqual(set(family.photos.all()), {a, b})
        self.assertEqual(set(sea.photos.all()), {a})       # podfolder nietknięty w widoku „Ten folder”
        trips.refresh_from_db()
        self.assertIsNone(trips.cover_id)                  # przeniesiona okładka przestaje nią być
        # „Cały album”: także z folderów w środku
        trips.photos.add(a)
        self.client.post(url, {'ids': [a.pk], 'picker_action': 'move_album', 'move_to': family.pk,
                               'move_from': trips.pk, 'album_scope': 'all'})
        self.assertFalse(trips.photos.filter(pk=a.pk).exists())
        self.assertFalse(sea.photos.filter(pk=a.pk).exists())
        # z galerii: ze wszystkich albumów do nowego albumu w folderze
        self.client.post(url, {'ids': [b.pk], 'picker_action': 'move_album',
                               'move_new': 'Nowy', 'move_new_parent': trips.pk, 'move_from': ''})
        new = Album.objects.get(name='Nowy')
        self.assertEqual(new.parent_id, trips.pk)
        self.assertEqual(list(b.albums.all()), [new])
        # przycisk w pasku zaznaczenia
        resp = self.client.get(trips.get_absolute_url())
        self.assertContains(resp, 'data-bulk-move')
        self.assertContains(resp, f'data-move-from="{trips.pk}"')

    def test_move_whole_album(self):
        year = Album.objects.create(name='2026')
        trip = Album.objects.create(name='Wakacje')
        sea = Album.objects.create(name='Morze', parent=trip)
        url = reverse('photos:album_move', args=[trip.pk])
        # do innego folderu – razem z folderami w środku
        resp = self.client.post(url, {'parent': year.pk, 'next': trip.get_absolute_url()})
        self.assertRedirects(resp, trip.get_absolute_url())
        trip.refresh_from_db()
        sea.refresh_from_db()
        self.assertEqual(trip.parent_id, year.pk)
        self.assertEqual(sea.parent_id, trip.pk)
        # nie do własnego podfolderu
        self.client.post(url, {'parent': sea.pk})
        trip.refresh_from_db()
        self.assertEqual(trip.parent_id, year.pk)
        # na poziom główny
        self.client.post(url, {'parent': ''})
        trip.refresh_from_db()
        self.assertIsNone(trip.parent_id)
        # do nowego folderu utworzonego w oknie przenoszenia
        self.client.post(url, {'parent': year.pk, 'new_folder': 'Lato'})
        trip.refresh_from_db()
        self.assertEqual(trip.parent.name, 'Lato')
        self.assertEqual(trip.parent.parent_id, year.pk)
        # opcja w menu albumu i na kafelku folderu
        resp = self.client.get(year.get_absolute_url())
        self.assertContains(resp, 'data-album-move')
        self.assertContains(resp, 'id="album-move-form"')

    def test_album_menu_download_and_add_to_printset(self):
        for name in ['a.jpg', 'b.jpg']:
            self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile(name, make_jpeg())]})
        a, b = Photo.objects.order_by('original_name')
        root = Album.objects.create(name='Rok')
        child = Album.objects.create(name='Lato', parent=root)
        root.photos.add(a)
        child.photos.add(b)
        resp = self.client.get(root.get_absolute_url())
        self.assertNotContains(resp, '⇩ ZIP</a>')
        self.assertContains(resp, 'Pobierz album')
        self.assertContains(resp, 'data-album-printset')
        # cały album (z folderami) do nowej listy, potem do istniejącej – bez powtórek
        url = reverse('photos:album_to_printset', args=[root.pk])
        resp = self.client.post(url, {'new_printset': 'Odbitki', 'next': root.get_absolute_url()})
        self.assertRedirects(resp, root.get_absolute_url())
        ps = PrintSet.objects.get(name='Odbitki')
        self.assertEqual(set(ps.photos.all()), {a, b})
        self.client.post(url, {'printset': ps.pk})
        self.assertEqual(ps.photos.count(), 2)
        # lista „Do wywołania” jako kafelki, katalog zna liczbę zdjęć albumów
        resp = self.client.get(reverse('photos:printsets'))
        self.assertContains(resp, 'ps-tile')
        resp = self.client.get(reverse('photos:printset_detail', args=[ps.pk]))
        totals = {x['name']: x['total'] for x in resp.context['picker_catalog']['albums']}
        self.assertEqual(totals, {'Rok': 2, 'Lato': 1})
        # w podglądzie jeden przycisk zamykania
        self.assertNotContains(resp, 'class="icon-btn" data-close aria-label="Zamknij">×</button>\n    </div>\n    <div class="rel"')

    def test_bulk_albums_and_zip_names(self):
        for name in ['a.jpg', 'b.jpg', 'c.jpg']:
            self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile(name, make_jpeg())]})
        a, b, c = Photo.objects.order_by('original_name')
        x = Album.objects.create(name='Święta 2025')
        y = Album.objects.create(name='Lato')
        y_child = Album.objects.create(name='Morze', parent=y)
        target = Album.objects.create(name='Archiwum')
        x.photos.add(a)
        y_child.photos.add(b)
        target.photos.add(c)
        # ZIP ma nazwę albumu
        resp = self.client.get(reverse('photos:album_download', args=[x.pk]))
        self.assertIn('wi', resp['Content-Disposition'])
        self.assertIn('.zip', resp['Content-Disposition'])
        self.assertNotIn(f'album-{x.pk}', resp['Content-Disposition'])
        resp = self.client.get(reverse('photos:albums_download'), {'ids': [x.pk, y.pk]})
        self.assertIn('Lato', resp['Content-Disposition'])
        with zipfile.ZipFile(io.BytesIO(b''.join(resp.streaming_content))) as z:
            self.assertEqual(len(z.namelist()), 2)       # a + b (z folderu w środku)
        url = reverse('photos:albums_bulk')
        # do wywołania – kilka albumów naraz
        self.client.post(url, {'album_ids': [x.pk, y.pk], 'action': 'printset', 'new_printset': 'Odbitki'})
        self.assertEqual(set(PrintSet.objects.get(name='Odbitki').photos.all()), {a, b})
        # przeniesienie kilku albumów; nie do środka zaznaczonego
        self.client.post(url, {'album_ids': [x.pk, y.pk], 'action': 'move', 'parent': y_child.pk})
        y.refresh_from_db()
        self.assertIsNone(y.parent_id)
        self.client.post(url, {'album_ids': [x.pk, y.pk], 'action': 'move', 'parent': target.pk})
        x.refresh_from_db(); y.refresh_from_db()
        self.assertEqual((x.parent_id, y.parent_id), (target.pk, target.pk))
        # usunięcie „tylko te albumy”: folder w środku przechodzi poziom wyżej
        self.client.post(url, {'album_ids': [x.pk, y.pk], 'action': 'delete', 'mode': 'only'})
        self.assertFalse(Album.objects.filter(pk__in=[x.pk, y.pk]).exists())
        y_child.refresh_from_db()
        self.assertEqual(y_child.parent_id, target.pk)
        self.assertEqual(Photo.objects.count(), 3)
        # usunięcie z folderami w środku
        self.client.post(url, {'album_ids': [target.pk], 'action': 'delete', 'mode': 'all'})
        self.assertFalse(Album.objects.exists())
        # kafelki mają pole zaznaczenia i pasek akcji
        Album.objects.create(name='Nowy')
        resp = self.client.get(reverse('photos:albums'))
        self.assertContains(resp, 'album-check')
        self.assertContains(resp, 'id="album-bar"')

    def test_bulk_apply_all_changes_at_once(self):
        for name in ['a.jpg', 'b.jpg']:
            self.client.post(reverse('photos:upload'), {'files': [SimpleUploadedFile(name, make_jpeg())]})
        a, b = Photo.objects.order_by('original_name')
        ania = Person.objects.create(name='Ania')
        ola = Person.objects.create(name='Ola')
        old = Album.objects.create(name='Stary')
        a.persons.add(ania)
        old.photos.add(a, b)
        # stan zaznaczonych: Ania na 1 z 2, album na obu
        data = self.client.get(reverse('photos:api_selection'), {'ids': [a.pk, b.pk]}).json()
        self.assertEqual(data['total'], 2)
        self.assertEqual(data['persons'], {str(ania.pk): 1})
        self.assertEqual(data['albums'], {str(old.pk): 2})
        resp = self.client.post(reverse('photos:bulk_action'), {
            'ids': [a.pk, b.pk], 'picker_action': 'apply',
            'add_person': [ola.pk], 'remove_person': [ania.pk], 'new_person': ['Bartek'],
            'remove_album': [old.pk], 'new_album': ['Nowy'], 'new_album_parent': [''],
            'new_printset': ['Odbitki'], 'date': '2024-05-01',
        })
        self.assertEqual(resp.status_code, 302)
        for p in (a, b):
            p.refresh_from_db()
            self.assertEqual({x.name for x in p.persons.all()}, {'Ola', 'Bartek'})
            self.assertEqual([x.name for x in p.albums.all()], ['Nowy'])
            self.assertEqual([x.name for x in p.print_sets.all()], ['Odbitki'])
            self.assertEqual(p.taken_date, dt.date(2024, 5, 1))
        # pasek: bez „+ / −” i bez „Ustaw”, jest „Zapisz”
        resp = self.client.get(reverse('photos:gallery'))
        self.assertContains(resp, 'data-bulk-save')
        self.assertNotContains(resp, 'value="set_date"')
        self.assertNotContains(resp, 'data-mode="add"')
        # albumy: przeniesienie i do wywołania jednym zapisem
        target = Album.objects.create(name='Cel')
        ps = PrintSet.objects.create(name='Druk')
        new = Album.objects.get(name='Nowy')
        self.client.post(reverse('photos:albums_bulk'), {
            'album_ids': [new.pk], 'action': 'apply', 'move': '1', 'parent': target.pk,
            'printset': [ps.pk], 'new_printset': ['Druk 2'],
        })
        new.refresh_from_db()
        self.assertEqual(new.parent_id, target.pk)
        self.assertEqual(ps.photos.count(), 2)
        self.assertEqual(PrintSet.objects.get(name='Druk 2').photos.count(), 2)
