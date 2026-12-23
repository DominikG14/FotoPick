from django.urls import path

from . import views

app_name = 'photos'

urlpatterns = [
    path('', views.gallery, name='gallery'),
    path('nowe/', views.new_photos, name='new_photos'),
    path('nowe/przejrzane/', views.mark_all_seen, name='mark_all_seen'),
    path('akcja/', views.bulk_action, name='bulk_action'),
    path('dodaj/', views.upload, name='upload'),

    path('zdjecie/<int:pk>/', views.photo_detail, name='photo_detail'),
    path('zdjecie/<int:pk>/nowe/', views.photo_toggle_new, name='photo_toggle_new'),
    path('zdjecie/<int:pk>/usun/', views.photo_delete, name='photo_delete'),
    path('api/zdjecia/', views.api_photos, name='api_photos'),
    path('api/zdjecie/<int:pk>/', views.api_photo, name='api_photo'),
    path('api/zaznaczone/', views.api_selection, name='api_selection'),
    path('api/zdjecie/<int:pk>/zmien/', views.api_photo_update, name='api_photo_update'),
    path('api/zdjecie/<int:pk>/usun/', views.api_photo_delete, name='api_photo_delete'),

    path('duplikaty/', views.duplicates, name='duplicates'),
    path('duplikaty/rozstrzygnij/', views.resolve_duplicates, name='resolve_duplicates'),
    path('duplikaty/identyczne/', views.auto_resolve_identical, name='auto_resolve_identical'),

    path('osoby/', views.persons, name='persons'),
    path('osoby/<int:pk>/edytuj/', views.person_edit, name='person_edit'),
    path('osoby/<int:pk>/usun/', views.person_delete, name='person_delete'),

    path('albumy/', views.albums, name='albums'),
    path('albumy/<int:pk>/', views.album_detail, name='album_detail'),
    path('albumy/akcja/', views.albums_bulk, name='albums_bulk'),
    path('albumy/pobierz/', views.albums_download, name='albums_download'),
    path('albumy/<int:pk>/usun/', views.album_delete, name='album_delete'),
    path('albumy/<int:pk>/przenies/', views.album_move, name='album_move'),
    path('albumy/<int:pk>/do-wywolania/', views.album_to_printset, name='album_to_printset'),
    path('albumy/<int:pk>/pobierz/', views.album_download, name='album_download'),
    path('albumy/<int:album_pk>/okladka/<int:photo_pk>/', views.set_album_cover, name='set_album_cover'),

    path('do-wywolania/', views.printsets, name='printsets'),
    path('do-wywolania/<int:pk>/', views.printset_detail, name='printset_detail'),
    path('do-wywolania/<int:pk>/usun/', views.printset_delete, name='printset_delete'),
    path('do-wywolania/<int:pk>/pobierz/', views.printset_download, name='printset_download'),
    path('do-wywolania/<int:pk>/drukuj/', views.printset_print, name='printset_print'),
    path('do-wywolania/<int:pk>/dodaj-album/', views.printset_add_album, name='printset_add_album'),
]
