from django.contrib import admin

from .models import Album, Person, Photo, PrintSet


@admin.register(Photo)
class PhotoAdmin(admin.ModelAdmin):
    list_display = ['original_name', 'taken_date', 'date_source', 'is_new', 'duplicate_pending', 'uploaded_at']
    list_filter = ['is_new', 'duplicate_pending', 'date_source', 'persons']
    search_fields = ['original_name']
    filter_horizontal = ['persons']


@admin.register(Person)
class PersonAdmin(admin.ModelAdmin):
    search_fields = ['name']


@admin.register(Album)
class AlbumAdmin(admin.ModelAdmin):
    list_display = ['name', 'cover', 'created_at']
    filter_horizontal = ['photos']


@admin.register(PrintSet)
class PrintSetAdmin(admin.ModelAdmin):
    list_display = ['name', 'status', 'created_at']
    filter_horizontal = ['photos']
