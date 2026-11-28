"""管理画面。アプリは表示専用なので、記録は閲覧と削除だけにする（追加・編集は不可）。

記録の正本はアプリの外のファイル。管理画面で値を直すと、次の取り込みで
ファイルの値に戻ってしまう（正本が2つになる）ので、編集の入口を作らない。
"""

from django.contrib import admin

from .models import BodyComposition, DailyHealth, Workout


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(BodyComposition)
class BodyCompositionAdmin(ReadOnlyAdmin):
    list_display = ("date", "user", "weight", "bmi", "body_fat", "muscle_mass", "bone_mass",
                    "visceral_fat", "bmr", "body_age", "body_water")
    list_filter = ("user",)
    date_hierarchy = "date"


@admin.register(DailyHealth)
class DailyHealthAdmin(ReadOnlyAdmin):
    list_display = ("date", "user", "steps", "exercise_min", "active_energy_kj", "resting_hr", "sleep_total_hr")
    list_filter = ("user",)
    date_hierarchy = "date"


@admin.register(Workout)
class WorkoutAdmin(ReadOnlyAdmin):
    list_display = ("start", "user", "kind", "duration_s", "distance_km", "avg_hr", "active_energy_kj")
    list_filter = ("user", "kind")
    date_hierarchy = "start"
