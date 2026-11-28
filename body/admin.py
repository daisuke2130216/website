from django.contrib import admin

from .models import BodyComposition, Exercise, Sleep


@admin.register(BodyComposition)
class BodyCompositionAdmin(admin.ModelAdmin):
    list_display = ("date", "user", "weight", "body_fat", "muscle_mass", "memo")
    list_filter = ("user",)
    date_hierarchy = "date"


@admin.register(Sleep)
class SleepAdmin(admin.ModelAdmin):
    list_display = ("date", "user", "hours")
    list_filter = ("user",)
    date_hierarchy = "date"


@admin.register(Exercise)
class ExerciseAdmin(admin.ModelAdmin):
    list_display = ("date", "user", "kind", "minutes", "distance_km")
    list_filter = ("user", "kind")
    date_hierarchy = "date"
