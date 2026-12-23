import datetime as dt
import json
import tempfile
from collections import OrderedDict

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F
from django.http import FileResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from .forms import AlbumForm, PersonForm, PrintSetForm
from .models import Album, Person, Photo, PrintSet, album_tree
from .services import ImportResult, build_zip, import_uploaded_file
from .templatetags.pl import pl

PAGE_SIZE = 120

MONTHS = ['styczeń', 'luty', 'marzec', 'kwiecień', 'maj', 'czerwiec',
          'lipiec', 'sierpień', 'wrzesień', 'październik', 'listopad', 'grudzień']


# --- pomocnicze -------------------------------------------------------------

def _redirect_back(request, fallback='photos:gallery'):
    target = request.POST.get('next') or request.GET.get('next') or request.META.get('HTTP_REFERER')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}):
        return redirect(target)
    return redirect(fallback)


def _parse_date(value):
    try:
        return dt.date.fromisoformat(value) if value else None
    except ValueError:
        return None


def _num(value, cast=float):
    try:
        return cast(str(value).replace(',', '.')) if value not in (None, '') else None
    except (TypeError, ValueError):
        return None


def _int_list(values):
    out = []
    for v in values:
        try:
            out.append(int(v))
        except (TypeError, ValueError):
            pass
    return out


def _album_with_subfolders(album_ids):
    """Wybrane albumy razem ze wszystkimi folderami w środku."""
    children = {}
    for pk, parent_id in Album.objects.values_list('pk', 'parent_id'):
        children.setdefault(parent_id, []).append(pk)
    out, stack = set(), list(album_ids)
    while stack:
        pk = stack.pop()
        if pk not in out:
            out.add(pk)
            stack.extend(children.get(pk, []))
    return out


def filter_photos(qs, params):
    """Filtry galerii na podstawie parametrów GET."""
    q = params.get('q', '').strip()
    if q:
        qs = qs.filter(original_name__icontains=q)

    person_ids = _int_list(params.getlist('person'))
    if person_ids:
        if params.get('match') == 'any':
            qs = qs.filter(persons__in=person_ids)
        elif params.get('match') == 'only':
            # wszystkie zaznaczone osoby i nikt poza nimi
            for pid in person_ids:
                qs = qs.filter(persons=pid)
            others = Photo.persons.through.objects.exclude(person_id__in=person_ids)
            qs = qs.exclude(pk__in=others.values('photo_id'))
        else:
            for pid in person_ids:
                qs = qs.filter(persons=pid)
    excluded_ids = _int_list(params.getlist('exclude_person'))
    if excluded_ids:
        if params.get('exclude_match') == 'all':
            # ukryj tylko zdjęcia, na których są wszystkie wykluczone osoby naraz
            together = Photo.objects.all()
            for pid in excluded_ids:
                together = together.filter(persons=pid)
            qs = qs.exclude(pk__in=together.values('pk'))
        else:
            qs = qs.exclude(persons__in=excluded_ids)

    album_ids = _int_list(params.getlist('album'))
    if album_ids:
        if params.get('album_match') == 'all':
            # zdjęcie musi być w każdym z wybranych albumów (lub w ich podfolderach)
            for aid in album_ids:
                qs = qs.filter(pk__in=Photo.objects.filter(
                    albums__in=_album_with_subfolders([aid])).values('pk'))
        else:
            qs = qs.filter(albums__in=_album_with_subfolders(album_ids))

    date_from = _parse_date(params.get('date_from'))
    date_to = _parse_date(params.get('date_to'))
    if date_from:
        qs = qs.filter(taken_date__gte=date_from)
    if date_to:
        qs = qs.filter(taken_date__lte=date_to)
    if params.get('no_date'):
        qs = qs.filter(taken_date__isnull=True)
    # konkretne lata / miesiące / dni: w obrębie jednego rodzaju „lub”, między rodzajami „i”
    years = _int_list(params.getlist('year'))
    months = [m for m in _int_list(params.getlist('month')) if 1 <= m <= 12]
    days = [d for d in _int_list(params.getlist('day')) if 1 <= d <= 31]
    if years:
        qs = qs.filter(taken_date__year__in=years)
    if months:
        qs = qs.filter(taken_date__month__in=months)
    if days:
        qs = qs.filter(taken_date__day__in=days)
    if params.get('new'):
        qs = qs.filter(is_new=True)

    size_min, size_max = _num(params.get('size_min')), _num(params.get('size_max'))
    if size_min is not None:
        qs = qs.filter(file_size__gte=int(size_min * 1024 * 1024))
    if size_max is not None:
        qs = qs.filter(file_size__lte=int(size_max * 1024 * 1024))

    width_min, height_min = _num(params.get('width_min'), int), _num(params.get('height_min'), int)
    if width_min:
        qs = qs.filter(width__gte=width_min)
    if height_min:
        qs = qs.filter(height__gte=height_min)
    orientation = params.get('orientation')
    if orientation == 'landscape':
        qs = qs.filter(width__gt=F('height'))
    elif orientation == 'portrait':
        qs = qs.filter(height__gt=F('width'))
    elif orientation == 'square':
        qs = qs.filter(width=F('height'))

    order = params.get('order', '-date')
    ordering = {
        '-date': ['-taken_date', '-uploaded_at', '-pk'],
        'date': ['taken_date', 'uploaded_at', 'pk'],
        '-added': ['-uploaded_at', '-pk'],
    }.get(order, ['-taken_date', '-uploaded_at', '-pk'])
    return qs.order_by(*ordering).distinct()


def _paginate(request, qs):
    page = Paginator(qs, PAGE_SIZE).get_page(request.GET.get('page'))
    query = request.GET.copy()
    query.pop('page', None)
    return page, query.urlencode()


def _grid_context(request, qs, **extra):
    page, querystring = _paginate(request, qs.prefetch_related('persons'))
    ctx = {
        'page': page,
        'querystring': querystring,
        'all_persons': Person.objects.all(),
        'all_albums': album_tree(),
        'all_printsets': PrintSet.objects.all(),
        'picker_catalog': picker_catalog(),
    }
    ctx.update(extra)
    return ctx


def _zip_name(name, fallback='album'):
    """Nazwa pliku ZIP z nazwy albumu (bez znaków niedozwolonych w nazwach plików)."""
    clean = ''.join('_' if ch in '<>:"/\\|?*' or ord(ch) < 32 else ch for ch in name).strip(' .')
    return (clean or fallback)[:120] + '.zip'


def _zip_response(photos, filename):
    tmp = tempfile.SpooledTemporaryFile(max_size=50 * 1024 * 1024)
    build_zip(photos, tmp)
    tmp.seek(0)
    return FileResponse(tmp, as_attachment=True, filename=filename, content_type='application/zip')


# --- galeria ----------------------------------------------------------------

def gallery(request):
    qs = filter_photos(Photo.objects.all(), request.GET)
    selected_persons = _int_list(request.GET.getlist('person'))
    excluded_persons = _int_list(request.GET.getlist('exclude_person'))
    selected_albums = _int_list(request.GET.getlist('album'))
    params = request.GET
    sel_years = set(_int_list(params.getlist('year')))
    sel_months = set(_int_list(params.getlist('month')))
    sel_days = set(_int_list(params.getlist('day')))
    album_paths = {a.pk: a.path_str for a in album_tree()}
    return render(request, 'photos/gallery.html', _grid_context(
        request, qs,
        selected_persons=selected_persons,
        selected_person_objs=Person.objects.filter(pk__in=selected_persons),
        excluded_person_objs=Person.objects.filter(pk__in=excluded_persons),
        without_active=bool(excluded_persons),
        selected_album_objs=[{'id': pk, 'path': album_paths[pk]} for pk in selected_albums if pk in album_paths],
        albums_active=bool(selected_albums),
        filters=params,
        persons_active=bool(selected_persons),
        dates_active=bool(params.get('date_from') or params.get('date_to') or params.get('no_date')),
        when_active=bool(sel_years or sel_months or sel_days),
        year_options=[{'value': y, 'on': y in sel_years} for y in _photo_years()],
        month_options=[{'value': i, 'label': m, 'on': i in sel_months} for i, m in enumerate(MONTHS, 1)],
        day_options=[{'value': d, 'on': d in sel_days} for d in range(1, 32)],
        size_active=bool(params.get('size_min') or params.get('size_max')),
        dims_active=bool(params.get('width_min') or params.get('height_min') or params.get('orientation')),
        total=qs.count(),
    ))


def _photo_years():
    return [d.year for d in Photo.objects.filter(taken_date__isnull=False)
            .dates('taken_date', 'year', order='DESC')]


def new_photos(request):
    qs = Photo.objects.filter(is_new=True).order_by('-uploaded_at')
    return render(request, 'photos/new_photos.html', _grid_context(request, qs, total=qs.count()))


@require_POST
def mark_all_seen(request):
    count = Photo.objects.filter(is_new=True).update(is_new=False)
    messages.success(request, f'Oznaczono {count} zdjęć jako przejrzane.')
    return redirect('photos:new_photos')


BULK_EDIT_ACTIONS = {
    'add_person', 'remove_person', 'add_album', 'remove_album',
    'add_printset', 'remove_printset', 'set_date', 'add_many', 'remove_many', 'move_album', 'apply',
}


def _bulk_targets(post, adding):
    """Osoby, albumy i listy do wywołania wybrane w oknie z zakładkami (po kilka naraz)."""
    people = list(Person.objects.filter(pk__in=_int_list(post.getlist('person'))))
    albums = list(Album.objects.filter(pk__in=_int_list(post.getlist('album'))))
    printsets = list(PrintSet.objects.filter(pk__in=_int_list(post.getlist('printset'))))
    if not adding:
        return people, albums, printsets
    for name in post.getlist('new_person'):
        name = name.strip()[:100]
        if name:
            person = Person.objects.get_or_create(name=name)[0]
            if person not in people:
                people.append(person)
    created = {}  # nowy album może leżeć w innym nowym albumie: rodzic „new:Nazwa”
    for name, parent in zip(post.getlist('new_album'), post.getlist('new_album_parent')):
        name = name.strip()[:150]
        if not name:
            continue
        if parent.isdigit():
            parent_obj = Album.objects.filter(pk=parent).first()
        else:
            parent_obj = created.get(parent[4:]) if parent.startswith('new:') else None
        album = Album.objects.create(name=name, parent=parent_obj)
        created[name] = album
        albums.append(album)
    for name in post.getlist('new_printset'):
        name = name.strip()[:150]
        if name:
            printsets.append(PrintSet.objects.create(name=name))
    return people, albums, printsets


def _apply_changes(request, photos, ids, count):
    """„Zapisz” w pasku zaznaczenia: wszystkie wybrane zmiany naraz
    (add_*/remove_* – istniejące, new_* – nowe pozycje, date – data)."""
    post = request.POST
    parts = []

    def ids_of(name):
        return _int_list(post.getlist(name))

    # nowe pozycje (zawsze dodawane)
    new_people = [Person.objects.get_or_create(name=n.strip()[:100])[0]
                  for n in post.getlist('new_person') if n.strip()]
    new_albums, created = [], {}
    for name, parent in zip(post.getlist('new_album'), post.getlist('new_album_parent')):
        name = name.strip()[:150]
        if not name:
            continue
        if parent.isdigit():
            parent_obj = Album.objects.filter(pk=parent).first()
        else:
            parent_obj = created.get(parent[4:]) if parent.startswith('new:') else None
        album = Album.objects.create(name=name, parent=parent_obj)
        created[name] = album
        new_albums.append(album)
    new_printsets = [PrintSet.objects.create(name=n.strip()[:150])
                     for n in post.getlist('new_printset') if n.strip()]

    for model, field, label, new_objs in (
        (Person, 'person', 'osoby', new_people),
        (Album, 'album', 'albumy', new_albums),
        (PrintSet, 'printset', 'do wywołania', new_printsets),
    ):
        added = list(model.objects.filter(pk__in=ids_of(f'add_{field}'))) + new_objs
        removed = list(model.objects.filter(pk__in=ids_of(f'remove_{field}')))
        for obj in added:
            obj.photos.add(*photos)
        for obj in removed:
            obj.photos.remove(*photos)
        if model is Album and removed:
            Album.objects.filter(pk__in=[a.pk for a in removed], cover_id__in=ids).update(cover=None)
        bits = []
        if added:
            bits.append('+ ' + ', '.join(f'„{o}”' for o in added))
        if removed:
            bits.append('− ' + ', '.join(f'„{o}”' for o in removed))
        if bits:
            parts.append(f'{label}: ' + ' '.join(bits))

    date = _parse_date(post.get('date'))
    if date:
        photos.update(taken_date=date, date_source=Photo.DATE_MANUAL)
        parts.append(f'data: {date:%d.%m.%Y}')

    if parts:
        messages.success(request, f'Zapisano zmiany dla {count} {pl(count, "zdjęcia,zdjęć,zdjęć")} – '
                                  + '; '.join(parts) + '.')
    else:
        messages.info(request, 'Nic nie zmieniono.')


def _move_to_album(request, photos, ids, count):
    """Przenosi zdjęcia do albumu: z bieżącego albumu (w albumie) albo ze wszystkich (w galerii)."""
    post = request.POST
    new_name = post.get('move_new', '').strip()[:150]
    if new_name:
        parent_id = post.get('move_new_parent', '')
        parent = Album.objects.filter(pk=parent_id).first() if parent_id.isdigit() else None
        target = Album.objects.create(name=new_name, parent=parent)
    else:
        move_to = post.get('move_to', '')
        target = Album.objects.filter(pk=move_to).first() if move_to.isdigit() else None
    if not target:
        messages.warning(request, 'Wybierz album.')
        return
    source = post.get('move_from', '')
    if source.isdigit():
        sources = {int(source)}
        if post.get('album_scope') == 'all':     # widok „Cały album”: także z folderów w środku
            album = Album.objects.filter(pk=source).first()
            if album:
                sources |= album.descendant_ids()
    else:
        sources = set(Album.objects.filter(photos__in=photos).values_list('pk', flat=True))
    sources.discard(target.pk)
    for album in Album.objects.filter(pk__in=sources):
        album.photos.remove(*photos)
    Album.objects.filter(pk__in=sources, cover_id__in=ids).update(cover=None)
    target.photos.add(*photos)
    messages.success(request, f'Przeniesiono {count} {pl(count, "zdjęcie,zdjęcia,zdjęć")} '
                              f'do albumu „{target.full_path}”.')


@require_POST
def bulk_action(request):
    ids = _int_list(request.POST.getlist('ids'))
    action = request.POST.get('action', '')
    photos = Photo.objects.filter(pk__in=ids)
    count = photos.count()

    if not count:
        messages.warning(request, 'Nie zaznaczono żadnych zdjęć.')
        return _redirect_back(request)

    action = request.POST.get('picker_action') or action

    def get_target(model, field, new_field):
        new_name = request.POST.get(new_field, '').strip()
        if new_name:
            if model is Person:
                return Person.objects.get_or_create(name=new_name)[0]
            if model is Album:
                parent = Album.objects.filter(pk=request.POST.get('new_album_parent') or None).first()
                return Album.objects.create(name=new_name, parent=parent)
            return model.objects.create(name=new_name)
        value = request.POST.get(field)
        return model.objects.filter(pk=value).first() if value and value.isdigit() else None

    if action == 'download':
        return _zip_response(photos.order_by('taken_date', 'uploaded_at'), 'zdjecia.zip')

    with transaction.atomic():
        # edycja zaznaczonych zdjęć oznacza, że zostały już obejrzane
        if action in BULK_EDIT_ACTIONS:
            photos.update(is_new=False)
        if action == 'seen':
            photos.update(is_new=False)
            messages.success(request, f'Oznaczono {count} zdjęć jako przejrzane.')
        elif action == 'unseen':
            photos.update(is_new=True)
            messages.success(request, f'Oznaczono {count} zdjęć jako nowe.')
        elif action in ('add_person', 'remove_person'):
            # kilka osób naraz: person=ID (wiele) oraz new_person=nazwa (wiele, tylko przy dodawaniu)
            people = list(Person.objects.filter(pk__in=_int_list(request.POST.getlist('person'))))
            if action == 'add_person':
                for name in request.POST.getlist('new_person'):
                    name = name.strip()[:100]
                    if name:
                        person = Person.objects.get_or_create(name=name)[0]
                        if person not in people:
                            people.append(person)
            names = ', '.join(f'„{p}”' for p in people)
            if not people:
                messages.warning(request, 'Wybierz osobę.')
            elif action == 'add_person':
                for person in people:
                    person.photos.add(*photos)
                messages.success(request, f'Dodano {names} do {count} zdjęć.')
            else:
                for person in people:
                    person.photos.remove(*photos)
                messages.success(request, f'Usunięto {names} z {count} zdjęć.')
        elif action in ('add_album', 'remove_album'):
            album = get_target(Album, 'album', 'new_album')
            if not album:
                messages.warning(request, 'Wybierz album.')
            elif action == 'add_album':
                album.photos.add(*photos)
                messages.success(request, f'Dodano {count} zdjęć do albumu „{album}”.')
            else:
                affected = {album.pk}
                if request.POST.get('album_scope') == 'all':  # widok „Cały album”: także z folderów w środku
                    affected |= album.descendant_ids()
                for target in Album.objects.filter(pk__in=affected):
                    target.photos.remove(*photos)
                Album.objects.filter(pk__in=affected, cover_id__in=ids).update(cover=None)
                messages.success(request, f'Usunięto {count} zdjęć z albumu „{album}”.')
        elif action == 'move_album':
            _move_to_album(request, photos, ids, count)
        elif action == 'apply':
            _apply_changes(request, photos, ids, count)
        elif action in ('add_printset', 'remove_printset'):
            printset = get_target(PrintSet, 'printset', 'new_printset')
            if not printset:
                messages.warning(request, 'Wybierz, do czego dodać zdjęcia.')
            elif action == 'add_printset':
                printset.photos.add(*photos)
                messages.success(request, f'Dodano {count} zdjęć do wywołania: „{printset}”.')
            else:
                printset.photos.remove(*photos)
                messages.success(request, f'Usunięto {count} zdjęć z „{printset}” (do wywołania).')
        elif action in ('add_many', 'remove_many'):
            adding = action == 'add_many'
            people, albums, printsets = _bulk_targets(request.POST, adding)
            if not (people or albums or printsets):
                messages.warning(request, 'Nic nie wybrano.')
            else:
                for obj in people + albums + printsets:
                    if adding:
                        obj.photos.add(*photos)
                    else:
                        obj.photos.remove(*photos)
                if albums and not adding:
                    Album.objects.filter(pk__in=[a.pk for a in albums], cover_id__in=ids).update(cover=None)
                parts = []
                for label, objs in (('osoby', people), ('albumy', albums), ('do wywołania', printsets)):
                    if objs:
                        parts.append(f'{label}: ' + ', '.join(f'„{o}”' for o in objs))
                verb = 'Dodano do' if adding else 'Usunięto z'
                messages.success(request, f'{verb} {count} zdjęć – ' + '; '.join(parts) + '.')
        elif action == 'set_date':
            date = _parse_date(request.POST.get('date'))
            if date:
                photos.update(taken_date=date, date_source=Photo.DATE_MANUAL)
                messages.success(request, f'Ustawiono datę {date:%d.%m.%Y} dla {count} zdjęć.')
            else:
                messages.warning(request, 'Podaj poprawną datę.')
        elif action == 'delete':
            names = set(photos.values_list('name_key', flat=True))
            for photo in photos:
                photo.delete()
            _refresh_duplicates(names)
            messages.success(request, f'Usunięto {count} zdjęć.')
        else:
            messages.warning(request, 'Nieznana akcja.')
    return _redirect_back(request)


# --- wgrywanie --------------------------------------------------------------

def upload(request):
    if request.method == 'POST':
        files = request.FILES.getlist('files')
        if not files:
            messages.warning(request, 'Wybierz pliki do wgrania.')
            return redirect('photos:upload')
        result = ImportResult()
        for f in files:
            result.merge(import_uploaded_file(f))
        target = _upload_album(request.POST)
        if target and (result.added or result.duplicates):
            target.photos.add(*{p.pk for p in result.added + result.duplicates})
        if result.added:
            messages.success(request, f'Dodano {len(result.added)} zdjęć.')
        if result.duplicates:
            messages.warning(
                request,
                f'{len(result.duplicates)} zdjęć ma nazwę, która już istnieje w bibliotece — '
                'rozstrzygnij je w zakładce „Duplikaty”.',
            )
        return render(request, 'photos/upload.html', {
            'result': result, 'target_album': target, 'picker_catalog': picker_catalog(),
        })
    preselected = request.GET.get('album', '')
    return render(request, 'photos/upload.html', {
        'picker_catalog': picker_catalog(),
        'preselected_album': Album.objects.filter(pk=preselected).first() if preselected.isdigit() else None,
    })


def _upload_album(post):
    """Album docelowy przy przesyłaniu: istniejący (album) albo nowy (new_album + new_album_parent)."""
    new_name = post.get('new_album', '').strip()
    if new_name:
        parent_id = post.get('new_album_parent', '')
        parent = Album.objects.filter(pk=parent_id).first() if parent_id.isdigit() else None
        return Album.objects.create(name=new_name[:150], parent=parent)
    album_id = post.get('album', '')
    return Album.objects.filter(pk=album_id).first() if album_id.isdigit() else None


# --- pojedyncze zdjęcie -----------------------------------------------------

def _context_queryset(ctx):
    """Kontekst przeglądania: tylko zdjęcia z danego folderu / całego albumu / do wywołania."""
    kind, _, pk = (ctx or '').partition(':')
    if not pk.isdigit():
        return None, None
    if kind in ('album', 'albumall'):
        album = Album.objects.filter(pk=pk).first()
        if not album:
            return None, None
        ids = {album.pk} | (album.descendant_ids() if kind == 'albumall' else set())
        qs = Photo.objects.filter(albums__in=ids).distinct().order_by('-taken_date', '-uploaded_at', '-pk')
        return qs, album
    if kind == 'printset':
        printset = PrintSet.objects.filter(pk=pk).first()
        if printset:
            return printset.photos.order_by('taken_date', 'uploaded_at', 'pk'), printset
    return None, None


def photo_detail(request, pk):
    photo = get_object_or_404(Photo, pk=pk)
    if photo.is_new:  # otwarcie zdjęcia = przejrzane
        photo.is_new = False
        photo.save(update_fields=['is_new'])

    ctx = request.GET.get('ctx', '')
    qs, owner = _context_queryset(ctx)
    ids = list(qs.values_list('pk', flat=True)) if qs is not None else []
    if photo.pk not in ids:
        owner, ctx = None, ''
        ids = list(Photo.objects.order_by('-taken_date', '-uploaded_at', '-pk').values_list('pk', flat=True))
    idx = ids.index(photo.pk)
    return render(request, 'photos/photo_detail.html', {
        'photo': photo,
        'prev_id': ids[idx - 1] if idx > 0 else None,
        'next_id': ids[idx + 1] if idx + 1 < len(ids) else None,
        'position': idx + 1, 'count': len(ids),
        'ctx_query': f'?ctx={ctx}' if owner else '',
        'owner_album': owner if isinstance(owner, Album) else None,
        'owner_printset': owner if isinstance(owner, PrintSet) else None,
        'same_name': Photo.objects.filter(name_key=photo.name_key).exclude(pk=photo.pk),
        'photo_json': photo_json(photo), 'picker_catalog': picker_catalog(),
    })


# --- API (zmiany zapisywane od razu, bez „Zapisz”) ----------------------------

def picker_catalog():
    """Dane dla okna wyboru osób / albumów / do wywołania."""
    return {
        'persons': [{'id': p.pk, 'name': p.name} for p in Person.objects.all()],
        'albums': [{'id': a.pk, 'name': a.name, 'path': a.path_str, 'depth': a.depth,
                    'parent': a.parent_id, 'total': a.total} for a in _albums_with_counts()],
        'printsets': [{'id': p.pk, 'name': p.name} for p in PrintSet.objects.all()],
    }


def photo_json(photo):
    paths = {a.pk: a.path_str for a in album_tree()}
    return {
        'id': photo.pk,
        'name': photo.original_name,
        'image': photo.image.url,
        'date': photo.taken_date.isoformat() if photo.taken_date else '',
        'date_display': photo.taken_date.strftime('%d.%m.%Y') if photo.taken_date else '',
        'date_source': photo.get_date_source_display(),
        'is_new': photo.is_new,
        'detail_url': photo.get_absolute_url(),
        'persons': [{'id': p.pk, 'name': p.name} for p in photo.persons.order_by('name')],
        'albums': sorted(({'id': a.pk, 'name': paths.get(a.pk, a.name)} for a in photo.albums.all()),
                         key=lambda x: x['name'].lower()),
        'printsets': [{'id': p.pk, 'name': p.name} for p in photo.print_sets.order_by('name')],
    }


def api_selection(request):
    """Ile z zaznaczonych zdjęć ma daną osobę / jest w danym albumie / do wywołania."""
    ids = _int_list(request.GET.getlist('ids'))

    def counts(through, key):
        rows = through.objects.filter(photo_id__in=ids).values(key).annotate(n=Count('photo_id'))
        return {str(r[key]): r['n'] for r in rows}

    return JsonResponse({
        'total': Photo.objects.filter(pk__in=ids).count(),
        'persons': counts(Photo.persons.through, 'person_id'),
        'albums': counts(Album.photos.through, 'album_id'),
        'printsets': counts(PrintSet.photos.through, 'printset_id'),
    })


def api_photo(request, pk):
    return JsonResponse(photo_json(get_object_or_404(Photo, pk=pk)))


def api_photos(request):
    qs = Photo.objects.all()
    tree = request.GET.get('in_tree', '')
    if tree.isdigit():  # tylko zdjęcia z albumu i jego folderów (wybór okładki)
        album = Album.objects.filter(pk=int(tree)).first()
        qs = qs.filter(albums__in={album.pk} | album.descendant_ids()) if album else qs.none()
    qs = filter_photos(qs, request.GET)
    page = Paginator(qs, 60).get_page(request.GET.get('page'))
    present = set()
    in_album, in_printset = request.GET.get('in_album', ''), request.GET.get('in_printset', '')
    if in_album.isdigit():
        present = set(Photo.objects.filter(albums=int(in_album)).values_list('pk', flat=True))
    elif in_printset.isdigit():
        present = set(Photo.objects.filter(print_sets=int(in_printset)).values_list('pk', flat=True))
    return JsonResponse({
        'photos': [{'id': p.pk, 'thumb': p.thumb_url, 'present': p.pk in present} for p in page.object_list],
        'page': page.number,
        'has_next': page.has_next(),
        'total': page.paginator.count,
    })


@require_POST
def api_photo_update(request, pk):
    photo = get_object_or_404(Photo, pk=pk)
    try:
        data = json.loads(request.body or b'{}')
    except ValueError:
        return JsonResponse({'error': 'Niepoprawne dane.'}, status=400)
    kind, op = data.get('kind'), data.get('op', 'add')
    created = None

    if kind in ('persons', 'albums', 'printsets'):
        new_name = str(data.get('new_name') or '').strip()[:150]
        if new_name:
            if kind == 'persons':
                obj = Person.objects.get_or_create(name=new_name[:100])[0]
            elif kind == 'albums':
                parent = Album.objects.filter(pk=data.get('parent') or None).first()
                obj = Album.objects.create(name=new_name, parent=parent)
            else:
                obj = PrintSet.objects.create(name=new_name)
            op = 'add'
            created = {'id': obj.pk, 'name': obj.name}
            if kind == 'albums':
                created.update(path=obj.full_path, depth=len(obj.ancestors()), parent=obj.parent_id)
        else:
            model = {'persons': Person, 'albums': Album, 'printsets': PrintSet}[kind]
            obj = model.objects.filter(pk=data.get('id')).first()
            if not obj:
                return JsonResponse({'error': 'Nie znaleziono.'}, status=404)
        relation = {'persons': photo.persons, 'albums': photo.albums, 'printsets': photo.print_sets}[kind]
        if op == 'remove':
            relation.remove(obj)
            if kind == 'albums' and obj.cover_id == photo.pk:
                obj.cover = None
                obj.save(update_fields=['cover'])
        else:
            relation.add(obj)
    elif kind == 'date':
        value = data.get('date') or ''
        date = _parse_date(value)
        if value and not date:
            return JsonResponse({'error': 'Niepoprawna data.'}, status=400)
        photo.taken_date = date
        photo.date_source = Photo.DATE_MANUAL if date else ''
        photo.save(update_fields=['taken_date', 'date_source'])
    elif kind == 'seen':
        photo.is_new = bool(data.get('is_new'))
        photo.save(update_fields=['is_new'])
    else:
        return JsonResponse({'error': 'Nieznana operacja.'}, status=400)

    result = photo_json(photo)
    result['created'] = created
    return JsonResponse(result)


@require_POST
def photo_toggle_new(request, pk):
    photo = get_object_or_404(Photo, pk=pk)
    photo.is_new = not photo.is_new
    photo.save(update_fields=['is_new'])
    return _redirect_back(request)


@require_POST
def api_photo_delete(request, pk):
    """Usunięcie zdjęcia z podglądu pełnoekranowego (bez przeładowania strony)."""
    photo = get_object_or_404(Photo, pk=pk)
    key = photo.name_key
    photo.delete()
    _refresh_duplicates({key})
    return JsonResponse({'ok': True})


@require_POST
def photo_delete(request, pk):
    photo = get_object_or_404(Photo, pk=pk)
    key = photo.name_key
    photo.delete()
    _refresh_duplicates({key})
    messages.success(request, 'Zdjęcie usunięte.')
    return redirect('photos:gallery')


@require_POST
def set_album_cover(request, album_pk, photo_pk):
    album = get_object_or_404(Album, pk=album_pk)
    photo = get_object_or_404(Photo, pk=photo_pk)
    album.photos.add(photo)
    album.cover = photo
    album.save(update_fields=['cover'])
    messages.success(request, f'Ustawiono okładkę albumu „{album}”.')
    return _redirect_back(request)


# --- duplikaty --------------------------------------------------------------

def _refresh_duplicates(name_keys):
    """Jeśli w grupie została tylko jedna fotka, zdejmij flagę duplikatu."""
    for key in name_keys:
        group = Photo.objects.filter(name_key=key)
        if group.count() <= 1:
            group.update(duplicate_pending=False)


def duplicates(request):
    pending = Photo.objects.filter(duplicate_pending=True).order_by('name_key', 'uploaded_at')
    keys = list(OrderedDict.fromkeys(pending.values_list('name_key', flat=True)))
    groups = []
    for key in keys:
        items = list(Photo.objects.filter(name_key=key).order_by('uploaded_at'))
        hashes = [p.file_hash for p in items]
        for p in items:
            p.identical_count = hashes.count(p.file_hash) - 1
        groups.append({'key': key, 'photos': items, 'all_identical': len(set(hashes)) == 1})
    return render(request, 'photos/duplicates.html', {'groups': groups})


@require_POST
def resolve_duplicates(request):
    key = request.POST.get('key', '')
    group = list(Photo.objects.filter(name_key=key))
    to_delete = [p for p in group if request.POST.get(f'decision_{p.pk}') == 'delete']
    if not group:
        return redirect('photos:duplicates')
    if len(to_delete) == len(group):
        messages.error(request, 'Nie można usunąć wszystkich zdjęć z grupy — zachowaj przynajmniej jedno '
                                '(albo usuń je z galerii).')
        return redirect('photos:duplicates')
    for photo in to_delete:
        photo.delete()
    Photo.objects.filter(name_key=key).update(duplicate_pending=False)
    messages.success(request, f'Rozstrzygnięto „{key}”: usunięto {len(to_delete)}, '
                              f'zachowano {len(group) - len(to_delete)}.')
    return redirect('photos:duplicates')


@require_POST
def auto_resolve_identical(request):
    """Dla każdej grupy usuń identyczne kopie (ten sam plik), zachowując najstarszą."""
    removed = 0
    keys = set(Photo.objects.filter(duplicate_pending=True).values_list('name_key', flat=True))
    for key in keys:
        seen = set()
        for photo in Photo.objects.filter(name_key=key).order_by('uploaded_at'):
            if photo.file_hash and photo.file_hash in seen:
                photo.delete()
                removed += 1
            else:
                seen.add(photo.file_hash)
    _refresh_duplicates(keys)
    messages.success(request, f'Usunięto {removed} identycznych kopii.')
    return redirect('photos:duplicates')


# --- osoby ------------------------------------------------------------------

def persons(request):
    form = PersonForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'Dodano osobę „{form.instance}”.')
        return redirect('photos:persons')
    items = Person.objects.annotate(n=Count('photos'))
    return render(request, 'photos/persons.html', {'form': form, 'persons': items})


@require_POST
def person_edit(request, pk):
    person = get_object_or_404(Person, pk=pk)
    form = PersonForm(request.POST, instance=person)
    if form.is_valid():
        form.save()
        messages.success(request, 'Zmieniono nazwę.')
    else:
        messages.error(request, 'Taka osoba już istnieje.')
    return redirect('photos:persons')


@require_POST
def person_delete(request, pk):
    person = get_object_or_404(Person, pk=pk)
    person.delete()
    messages.success(request, f'Usunięto tag „{person.name}”.')
    return redirect('photos:persons')


# --- albumy (foldery) --------------------------------------------------------

def _folder_qs(qs):
    return (qs.annotate(n=Count('photos', distinct=True), sub=Count('children', distinct=True))
              .select_related('cover').order_by('name'))


def albums(request):
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        if name:
            album = Album.objects.create(name=name[:150])
            messages.success(request, f'Utworzono album „{album}”.')
            return redirect(album)
        messages.warning(request, 'Podaj nazwę albumu.')
        return redirect('photos:albums')
    return render(request, 'photos/albums.html', {
        'folders': _folder_qs(Album.objects.filter(parent=None)),
        'picker_catalog': picker_catalog(),
    })


def album_detail(request, pk):
    album = get_object_or_404(Album, pk=pk)
    form = AlbumForm(instance=album)
    if request.method == 'POST':
        if request.POST.get('form') == 'child':
            name = request.POST.get('name', '').strip()
            if name:
                child = Album.objects.create(name=name[:150], parent=album)
                messages.success(request, f'Utworzono podfolder „{child}”.')
            return redirect(album)
        form = AlbumForm(request.POST, instance=album)
        if form.is_valid():
            form.save()
            messages.success(request, 'Zapisano album.')
            return _redirect_back(request, album)
    show_all = request.GET.get('all') == '1'
    album_ids = {album.pk} | (album.descendant_ids() if show_all else set())
    qs = filter_photos(Photo.objects.filter(albums__in=album_ids), request.GET)
    return render(request, 'photos/album_detail.html', _grid_context(
        request, qs, album=album, form=form, total=qs.count(),
        breadcrumbs=album.ancestors(),
        folders=[] if show_all else _folder_qs(album.children.all()),
        show_all=show_all,
        add_tile=True,
        has_children=album.children.exists(),
        detail_ctx=f"{'albumall' if show_all else 'album'}:{album.pk}",
    ))


@require_POST
def album_move(request, pk):
    """Przenosi cały album (z folderami w środku) do innego folderu lub na poziom główny."""
    album = get_object_or_404(Album, pk=pk)
    parent_id = request.POST.get('parent', '')
    parent = Album.objects.filter(pk=parent_id).first() if parent_id.isdigit() else None
    if parent_id.isdigit() and not parent:
        messages.warning(request, 'Nie ma takiego folderu.')
        return _redirect_back(request, album)
    if parent and parent.pk in ({album.pk} | album.descendant_ids()):
        messages.warning(request, 'Albumu nie można przenieść do niego samego ani do folderu w jego środku.')
        return _redirect_back(request, album)
    with transaction.atomic():
        new_name = request.POST.get('new_folder', '').strip()[:150]
        if new_name:   # „Nowy folder” w oknie przenoszenia: najpierw powstaje folder, potem przeniesienie
            parent = Album.objects.create(name=new_name, parent=parent)
        if album.parent_id == (parent.pk if parent else None):
            messages.info(request, f'Album „{album.name}” już tu jest.')
            return _redirect_back(request, album)
        album.parent = parent
        album.save(update_fields=['parent'])
    where = f'do „{parent.full_path}”' if parent else 'na poziom główny'
    messages.success(request, f'Przeniesiono album „{album.name}” {where}.')
    return _redirect_back(request, album)


@require_POST
def album_delete(request, pk):
    album = get_object_or_404(Album, pk=pk)
    parent = album.parent
    msg = f'Usunięto album „{album.name}”'
    with transaction.atomic():
        if request.POST.get('mode') == 'only':
            # foldery w środku przechodzą poziom wyżej, usuwany jest tylko ten album
            moved = album.children.update(parent=parent)
            if moved:
                where = f'„{parent.name}”' if parent else 'poziom główny'
                msg += f', foldery w środku ({moved}) przeniesiono do: {where}'
        else:
            inner = len(album.descendant_ids())
            if inner:
                msg += f' razem z folderami w środku ({inner})'
        album.delete()  # pozostałe foldery w środku usuwają się razem z nim (CASCADE)
    messages.success(request, msg + '. Zdjęcia pozostały w bibliotece.')
    return redirect(parent) if parent else redirect('photos:albums')


def album_download(request, pk):
    album = get_object_or_404(Album, pk=pk)
    album_ids = {album.pk} | (album.descendant_ids() if request.GET.get('all') == '1' else set())
    photos = Photo.objects.filter(albums__in=album_ids).distinct().order_by('taken_date', 'uploaded_at', 'pk')
    return _zip_response(photos, _zip_name(album.name))


def albums_download(request):
    """ZIP z kilku zaznaczonych albumów (razem z folderami w środku)."""
    albums = list(Album.objects.filter(pk__in=_int_list(request.GET.getlist('ids'))).order_by('name'))
    if not albums:
        messages.warning(request, 'Nie zaznaczono żadnych albumów.')
        return _redirect_back(request, 'photos:albums')
    ids = set()
    for album in albums:
        ids |= {album.pk} | album.descendant_ids()
    photos = Photo.objects.filter(albums__in=ids).distinct().order_by('taken_date', 'uploaded_at', 'pk')
    if len(albums) <= 3:
        name = ' + '.join(a.name for a in albums)
    else:
        name = f'Albumy ({len(albums)})'
    return _zip_response(photos, _zip_name(name))


@require_POST
def albums_bulk(request):
    """Akcje na kilku zaznaczonych albumach: przeniesienie, do wywołania, usunięcie."""
    albums = list(Album.objects.filter(pk__in=_int_list(request.POST.getlist('album_ids'))))
    action = request.POST.get('action', '')
    n = len(albums)
    if not albums:
        messages.warning(request, 'Nie zaznaczono żadnych albumów.')
        return _redirect_back(request, 'photos:albums')
    label = f'{n} {pl(n, "album,albumy,albumów")}'
    with transaction.atomic():
        if action == 'move':
            parent_id = request.POST.get('parent', '')
            parent = Album.objects.filter(pk=parent_id).first() if parent_id.isdigit() else None
            blocked = set()
            for album in albums:
                blocked |= {album.pk} | album.descendant_ids()
            if parent and parent.pk in blocked:
                messages.warning(request, 'Albumów nie można przenieść do nich samych ani do folderów w ich środku.')
                return _redirect_back(request, 'photos:albums')
            new_name = request.POST.get('new_folder', '').strip()[:150]
            if new_name:
                parent = Album.objects.create(name=new_name, parent=parent)
            for album in albums:
                album.parent = parent
                album.save(update_fields=['parent'])
            where = f'do „{parent.full_path}”' if parent else 'na poziom główny'
            messages.success(request, f'Przeniesiono {label} {where}.')
        elif action == 'printset':
            new_name = request.POST.get('new_printset', '').strip()[:150]
            if new_name:
                printset = PrintSet.objects.create(name=new_name)
            else:
                value = request.POST.get('printset', '')
                printset = PrintSet.objects.filter(pk=value).first() if value.isdigit() else None
            if not printset:
                messages.warning(request, 'Wybierz, do czego dodać albumy.')
                return _redirect_back(request, 'photos:albums')
            added = sum(_add_album_to_printset(album, printset) for album in albums)
            messages.success(request, f'Dodano {added} {pl(added, "zdjęcie,zdjęcia,zdjęć")} z {n} '
                                      f'{pl(n, "albumu,albumów,albumów")} do wywołania: „{printset.name}”.')
        elif action == 'apply':
            parts = []
            if request.POST.get('move') == '1':
                parent_id = request.POST.get('parent', '')
                parent = Album.objects.filter(pk=parent_id).first() if parent_id.isdigit() else None
                blocked = set()
                for album in albums:
                    blocked |= {album.pk} | album.descendant_ids()
                if parent and parent.pk in blocked:
                    messages.warning(request, 'Albumów nie można przenieść do nich samych ani do folderów w ich środku.')
                    return _redirect_back(request, 'photos:albums')
                new_name = request.POST.get('new_folder', '').strip()[:150]
                if new_name:
                    parent = Album.objects.create(name=new_name, parent=parent)
                for album in albums:
                    album.parent = parent
                    album.save(update_fields=['parent'])
                parts.append('przeniesiono ' + (f'do „{parent.full_path}”' if parent else 'na poziom główny'))
            printsets = list(PrintSet.objects.filter(pk__in=_int_list(request.POST.getlist('printset'))))
            printsets += [PrintSet.objects.create(name=n.strip()[:150])
                          for n in request.POST.getlist('new_printset') if n.strip()]
            for printset in printsets:
                added = sum(_add_album_to_printset(album, printset) for album in albums)
                parts.append(f'do wywołania „{printset.name}”: +{added} {pl(added, "zdjęcie,zdjęcia,zdjęć")}')
            if parts:
                messages.success(request, f'Zapisano zmiany dla {n} {pl(n, "albumu,albumów,albumów")}: ' + '; '.join(parts) + '.')
            else:
                messages.info(request, 'Nic nie zmieniono.')
        elif action == 'delete':
            only = request.POST.get('mode') == 'only'
            # od najgłębszych: foldery w środku przechodzą poziom wyżej po kolei
            for album in sorted(albums, key=lambda a: -len(a.ancestors())):
                album = Album.objects.filter(pk=album.pk).first()
                if not album:
                    continue                     # usunięty już razem z albumem nadrzędnym
                if only:
                    album.children.update(parent=album.parent_id)
                album.delete()
            msg = f'Usunięto {label}'
            msg += ' (foldery w środku przeniesiono poziom wyżej)' if only else ''
            messages.success(request, msg + '. Zdjęcia pozostały w bibliotece.')
        else:
            messages.warning(request, 'Nieznana akcja.')
    return _redirect_back(request, 'photos:albums')


# --- do wywołania ----------------------------------------------------

def printsets(request):
    form = PrintSetForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        ps = form.save()
        messages.success(request, f'Dodano „{ps}” do wywołania.')
        return redirect(ps)
    items = PrintSet.objects.annotate(n=Count('photos')).prefetch_related('photos')
    return render(request, 'photos/printsets.html', {'form': form, 'printsets': items})


def printset_detail(request, pk):
    printset = get_object_or_404(PrintSet, pk=pk)
    form = PrintSetForm(request.POST or None, instance=printset)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, 'Zapisano zmiany.')
        return redirect(printset)
    qs = printset.photos.order_by('taken_date', 'uploaded_at', 'pk')
    return render(request, 'photos/printset_detail.html', _grid_context(
        request, qs, printset=printset, form=form, total=qs.count(),
        detail_ctx=f'printset:{printset.pk}',
    ))


def _albums_with_counts():
    """Drzewo albumów z liczbą zdjęć łącznie z podfolderami."""
    tree = album_tree()
    children, photo_ids = {}, {}
    for a in tree:
        children.setdefault(a.parent_id, []).append(a.pk)
    for album_id, photo_id in Album.photos.through.objects.values_list('album_id', 'photo_id'):
        photo_ids.setdefault(album_id, set()).add(photo_id)

    def collect(pk):
        ids = set(photo_ids.get(pk, ()))
        for child in children.get(pk, []):
            ids |= collect(child)
        return ids

    for a in tree:
        a.total = len(collect(a.pk))
    return tree


@require_POST
def printset_add_album(request, pk):
    printset = get_object_or_404(PrintSet, pk=pk)
    album = get_object_or_404(Album, pk=request.POST.get('album') or 0)
    added = _add_album_to_printset(album, printset)
    if added:
        messages.success(request, f'Dodano {added} {pl(added, "zdjęcie,zdjęcia,zdjęć")} z albumu „{album.name}”.')
    else:
        messages.info(request, f'Wszystkie zdjęcia z albumu „{album.name}” już tu są.')
    return redirect(printset)


def _add_album_to_printset(album, printset):
    """Dodaje cały album (z folderami w środku); zwraca liczbę nowo dodanych zdjęć."""
    photos = Photo.objects.filter(albums__in={album.pk} | album.descendant_ids()).distinct()
    before = printset.photos.count()
    printset.photos.add(*photos)
    return printset.photos.count() - before


@require_POST
def album_to_printset(request, pk):
    """„Dodaj do wywołania” z menu albumu: cały album do istniejącej lub nowej listy."""
    album = get_object_or_404(Album, pk=pk)
    new_name = request.POST.get('new_printset', '').strip()[:150]
    if new_name:
        printset = PrintSet.objects.create(name=new_name)
    else:
        value = request.POST.get('printset', '')
        printset = PrintSet.objects.filter(pk=value).first() if value.isdigit() else None
    if not printset:
        messages.warning(request, 'Wybierz, do czego dodać album.')
        return _redirect_back(request, album)
    added = _add_album_to_printset(album, printset)
    if added:
        messages.success(request, f'Dodano {added} {pl(added, "zdjęcie,zdjęcia,zdjęć")} z albumu „{album.name}” '
                                  f'do wywołania: „{printset.name}”.')
    else:
        messages.info(request, f'Wszystkie zdjęcia z albumu „{album.name}” już są w „{printset.name}”.')
    return _redirect_back(request, album)


def printset_download(request, pk):
    printset = get_object_or_404(PrintSet, pk=pk)
    return _zip_response(printset.photos.order_by('taken_date', 'uploaded_at'),
                         f'do-wywolania-{printset.pk}.zip')


def printset_print(request, pk):
    printset = get_object_or_404(PrintSet, pk=pk)
    return render(request, 'photos/printset_print.html', {
        'printset': printset,
        'photos': printset.photos.order_by('taken_date', 'uploaded_at'),
    })


@require_POST
def printset_delete(request, pk):
    printset = get_object_or_404(PrintSet, pk=pk)
    printset.delete()
    messages.success(request, f'Usunięto „{printset.name}”.')
    return redirect('photos:printsets')


# --- context processor -------------------------------------------------------

def nav_counts(request):
    return {
        'nav_new_count': Photo.objects.filter(is_new=True).count(),
        'nav_dup_count': Photo.objects.filter(duplicate_pending=True)
                                      .values('name_key').distinct().count(),
    }
