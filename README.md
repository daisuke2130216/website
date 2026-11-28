# BodyLog（体づくりダッシュボード）

体組成・運動・睡眠を記録して推移を見る Django アプリです。
**同じビュー・同じデータから、PC用とスマホ用のテンプレートを作り分ける**方法の学習を目的にしています。

## 起動方法

Python 3.12 以上（Django 5.2）。

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_sample --password 'お好きなパスワード'   # ユーザー demo と180日分のサンプルデータ
python manage.py runserver
```

http://127.0.0.1:8000/ を開き、`demo` / 指定したパスワードでログインします。

- `--password` を省略すると、新規ユーザーにはランダムなパスワードを作って表示します
- `--user taro` で別ユーザー、`--days 60` で日数、`--seed 2` で別パターンのデータ
- 指定ユーザーの記録は作り直されます（他のユーザーの記録はそのまま）
- 管理画面を使う場合は `python manage.py createsuperuser`

スマホから同じ LAN 内で確認する場合：

```bash
DJANGO_ALLOWED_HOSTS=192.168.x.x python manage.py runserver 0.0.0.0:8000
```

## 画面

| URL | PC表示 | スマホ表示 |
|---|---|---|
| `/` | 期間指定の推移グラフ4種（体重＋7日平均・体脂肪率・運動時間（種類別）・睡眠時間）、期間のまとめ、週ごと／月ごとの比較表 | 今日の数値（体重・体脂肪率・筋肉量・睡眠・運動）、直近7日の傾向（前の7日と比較）、日ごとの記録 |
| `/?range=30` `/?range=180` `/?range=365` | 期間のプリセット（既定は90日） | （同じ画面） |
| `/?start=2026-09-01&end=2026-11-30` | 任意の期間 | （同じ画面） |
| `/record/` | 今日の記録の入力・修正＋最近14日の一覧 | 今日の記録をすばやく入力（数値テンキー、よく使う値のボタン） |
| `/record/2026-11-27/` | 指定した日の記録 | 同左 |
| `/login/` `/logout/` | ログイン／ログアウト（Django 標準） | 同左 |
| `/admin/` | Django 管理画面 | — |

どのページも URL に `?view=pc` / `?view=mobile` を付けると表示を手動で切り替えられます（`?view=auto` で自動判定に戻す）。画面下部にも切替リンクがあります。

## PC用とスマホ用の切り替えの仕組み

```
リクエスト → DeviceMiddleware → ビュー → render_for_device()
              request.device を決める   同じ context   templates/pc/… か templates/mobile/… を選ぶ
```

1. **判定**（`body/device.py` の `DeviceMiddleware`、判定はここ1か所だけ）
   1. `?view=pc` / `?view=mobile` があればそれに従い、cookie に保存
   2. cookie があればそれに従う（手動切替を次のページでも維持）
   3. なければ User-Agent に `iPhone`、`Android … Mobile` などがあるかで判定（タブレットは PC 扱い）
2. **ビュー**（`body/views.py`）は端末を気にせず同じ context を作る
3. **テンプレート選択**：`render_for_device(request, "body/dashboard.html", context)` が
   `["mobile/body/dashboard.html", "body/dashboard.html"]` のような候補リストを Django の `render()` に渡す。
   `render()` は候補を順に探して最初に見つかったものを使う。クラスビュー（ログイン画面）は `DeviceTemplateMixin` で同じことをしている
4. 同じ URL でも端末で HTML が変わるので、レスポンスに `Vary: User-Agent, Cookie` を付けてキャッシュの取り違えを防ぐ

CSS のメディアクエリ（画面幅で見た目だけ変える方式）にしなかったのは、PC とスマホで**見せる内容自体が違う**ためです。スマホ用ページはグラフのライブラリを読み込まず、傾向はサーバーで作る小さな SVG で表示しています。

```
templates/
  partials/            PC・スマホ共通の部品（メッセージ、切替リンク、ログインフォーム）
  pc/base.html         PC用レイアウト（上部ナビ）＋ pc.css
  pc/body/…            PC用の画面
  mobile/base.html     スマホ用レイアウト（下部タブバー）＋ mobile.css
  mobile/body/…        スマホ用の画面
static/css/base.css    共通の色・部品
```

## データ

| モデル | 項目 | 重複の扱い |
|---|---|---|
| `BodyComposition` 体組成 | 日付、体重、体脂肪率、筋肉量、メモ | 1ユーザー1日1件（DB の一意制約）。保存すると上書き |
| `Sleep` 睡眠 | 日付（起床日）、睡眠時間 | 1ユーザー1日1件 |
| `Exercise` 運動 | 日付、種類（ウォーク・ラン・坂ダッシュ・筋トレ・バイク・その他）、時間（分）、距離（km・任意） | 1日に何件でも |

記録はログインユーザーごとに分かれていて、他人の記録は表示・削除できません。
入力フォームで空欄にした項目は「変更しない」扱いです（入力し忘れで記録が消えないように）。消すときは削除ボタンを使います。

## 認証

`settings.py` の `LoginRequiredMiddleware`（Django 5.1 以降の標準機能）で、**全画面をログイン必須**にしています。
ビューごとに `@login_required` を付ける方式と違い、新しく足したビューで付け忘れることがありません。ログインは30日間有効です。

## テスト

```bash
python manage.py test body
```

端末判定（User-Agent・手動切替・cookie・Vary ヘッダー）、ログイン必須、1日1件の制約、集計、入力・削除、他ユーザーの記録の保護、サンプルデータ生成を確認しています。

## 外部公開するとき

```bash
export DJANGO_DEBUG=false
export DJANGO_SECRET_KEY='<十分に長いランダム文字列>'
export DJANGO_ALLOWED_HOSTS=body.example.com
export DJANGO_CSRF_TRUSTED_ORIGINS=https://body.example.com
python manage.py collectstatic --noinput
gunicorn config.wsgi
```

静的ファイルは WhiteNoise が配信します。HTTPS 化の設定（`DJANGO_SECURE_SSL_REDIRECT` など）は `config/settings.py` の冒頭を参照してください。
