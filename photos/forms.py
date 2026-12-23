from django import forms

from .models import Album, Person, Photo, PrintSet, album_tree


class DateInput(forms.DateInput):
    input_type = 'date'

    def __init__(self, **kwargs):
        super().__init__(format='%Y-%m-%d', **kwargs)


class PersonForm(forms.ModelForm):
    class Meta:
        model = Person
        fields = ['name']
        widgets = {'name': forms.TextInput(attrs={'placeholder': 'np. Ania'})}


class AlbumForm(forms.ModelForm):
    class Meta:
        model = Album
        fields = ['name', 'parent', 'cover']
        widgets = {'cover': forms.HiddenInput}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        exclude = set()
        if self.instance.pk:
            exclude = {self.instance.pk} | self.instance.descendant_ids()
        tree = album_tree(exclude_ids=exclude)
        field = self.fields['parent']
        field.label = 'Folder nadrzędny'
        field.empty_label = '— poziom główny —'
        field.queryset = Album.objects.exclude(pk__in=exclude)
        field.choices = [('', field.empty_label)] + [(a.pk, a.indent + a.name) for a in tree]
        self.fields['cover'].required = False
        self.fields['cover'].queryset = Photo.objects.all()


class PrintSetForm(forms.ModelForm):
    class Meta:
        model = PrintSet
        fields = ['name', 'status']
