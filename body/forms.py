from django import forms
from django.core.validators import MaxValueValidator, MinValueValidator
from decimal import Decimal

from .models import BodyComposition, Exercise, Sleep


def _decimal(label, lo, hi, step, places=1, **attrs):
    return forms.DecimalField(
        label=label, required=False, decimal_places=places, max_digits=5,
        validators=[MinValueValidator(Decimal(str(lo))), MaxValueValidator(Decimal(str(hi)))],
        # inputmode="decimal" でスマホに小数点つきテンキーを出す
        widget=forms.NumberInput(attrs={"step": step, "inputmode": "decimal", **attrs}),
    )


class DailyForm(forms.Form):
    """1日1件の項目（体組成・睡眠）をまとめて入力するフォーム。

    空欄の項目は「変更しない」。記録を消したいときは削除ボタンを使う
    （空欄を削除と解釈すると、入力し忘れで記録が消えてしまうため）。
    """

    weight = _decimal("体重", 20, 300, "0.1", autocomplete="off")
    body_fat = _decimal("体脂肪率", 1, 70, "0.1")
    muscle_mass = _decimal("筋肉量", 5, 150, "0.1")
    sleep_hours = _decimal("睡眠時間", 0, 24, "0.5")
    memo = forms.CharField(label="メモ", required=False, max_length=200,
                           widget=forms.TextInput(attrs={"placeholder": "例：外食あり、脚が張っている"}))

    def __init__(self, *args, user=None, day=None, **kwargs):
        self.user, self.day = user, day
        super().__init__(*args, **kwargs)
        self.body = BodyComposition.objects.filter(user=user, date=day).first()
        self.sleep = Sleep.objects.filter(user=user, date=day).first()
        if not self.is_bound:
            if self.body:
                self.initial.update(weight=self.body.weight, body_fat=self.body.body_fat,
                                    muscle_mass=self.body.muscle_mass, memo=self.body.memo)
            if self.sleep:
                self.initial["sleep_hours"] = self.sleep.hours

    def clean(self):
        data = super().clean()
        has_body_detail = any(data.get(k) not in (None, "") for k in ("body_fat", "muscle_mass", "memo"))
        if has_body_detail and data.get("weight") is None and not self.body:
            self.add_error("weight", "体脂肪率・筋肉量・メモを記録するときは体重も入力してください。")
        if not self.errors and data.get("weight") is None and not has_body_detail and data.get("sleep_hours") is None:
            raise forms.ValidationError("記録する値を1つ以上入力してください。")
        return data

    def save(self) -> list[str]:
        """保存して、保存した項目名のリストを返す。"""
        data, saved = self.cleaned_data, []
        body_values = {k: data[k] for k in ("weight", "body_fat", "muscle_mass") if data.get(k) is not None}
        if data.get("memo"):
            body_values["memo"] = data["memo"]
        if body_values:
            BodyComposition.objects.update_or_create(user=self.user, date=self.day, defaults=body_values)
            saved.append("体組成")
        if data.get("sleep_hours") is not None:
            Sleep.objects.update_or_create(user=self.user, date=self.day, defaults={"hours": data["sleep_hours"]})
            saved.append("睡眠")
        return saved


class ExerciseForm(forms.ModelForm):
    class Meta:
        model = Exercise
        fields = ["kind", "minutes", "distance_km"]
        widgets = {
            "kind": forms.RadioSelect,
            "minutes": forms.NumberInput(attrs={"inputmode": "numeric", "min": 1, "max": 600}),
            "distance_km": forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01", "min": 0}),
        }
        labels = {"distance_km": "距離（任意）"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # ModelForm は選択肢の先頭に空欄「---------」を足すので、ラジオボタンでは外す
        self.fields["kind"].choices = Exercise.Kind.choices
