# BodyLog（体づくりダッシュボード）

体組成・活動（歩数・エクササイズ・ワークアウト）・睡眠の推移を見る Django アプリです（**表示専用**）。
**同じビュー・同じデータから、PC用とスマホ用のテンプレートを作り分ける**方法の学習を目的にしています。

## 表示専用にした理由

記録の正本は、アプリの外にあるファイルです。

- 体組成：Google ドライブの「体組成ログ.md」
- 日次の健康データ（歩数・エクササイズ・心拍・睡眠など）とワークアウト：iPhone アプリ「Health Auto Export」の CSV

アプリでも入力・編集できると、ファイルとアプリの2か所に正本ができ、どちらが正しいか分からなくなります。
そのため**正本を1つにする**ことを優先し、アプリは「ファイルを取り込んで表示するだけ」にしました。

- 記録の入力・編集・削除画面（旧 `/record/`）は削除しました
- 管理画面も閲覧と削除のみ（追加・編集は不可）
- 値を直したいときはファイルを直して取り込み直します。同じ日付（ワークアウトは種類＋開始日時）は**ファイルの内容で上書き**されるので、何度取り込んでも結果は同じです

## 起動方法

Python 3.12 以上（Django 5.2）。

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_sample --password 'お好きなパスワード'   # ユーザー demo と180日分の仮データ
python manage.py import_body_md samples/体組成ログ_サンプル.md --user demo          # 取り込みの動作確認（任意）
python manage.py import_health_export body/tests/fixtures/health/*.csv --user demo  # 同上（架空の CSV）
python manage.py runserver
```

http://127.0.0.1:8000/ を開き、`demo` / 指定したパスワードでログインします。

- `--password` を省略すると、新規ユーザーにはランダムなパスワードを作って表示します
- `--user taro` で別ユーザー、`--days 60` で日数、`--seed 2` で別パターンのデータ
- 指定ユーザーの記録は作り直されます（他のユーザーの記録はそのまま）
- 仮データの日次データ・ワークアウトも、実物と同じ列名の CSV を作って本番と同じ取り込み処理に通しています
- 本番のデータは仮データではなく、下の「取り込み」で入れます
- 管理画面を使う場合は `python manage.py createsuperuser`

### スマホから見る（Windows + Tailscale）

PC とスマホに [Tailscale](https://tailscale.com) を入れて同じアカウントでログインしておけば、
**`run_server.bat` をダブルクリック**するだけで、家の中でも外出先でもスマホから見られます。

- Tailscale のアドレス（`100.x.x.x`）を自動で読み取り、`DJANGO_ALLOWED_HOSTS` に設定して起動します
- 起動画面に「スマホから開く : http://100.x.x.x:8000/」と表示されるので、そのアドレスをスマホで開きます
- Tailscale の通信は暗号化され、インターネットには公開されません。PC が起動していてスリープしていないことが条件です
- PC の起動時に自動で動かすには、`run_server.bat` の**ショートカット**をスタートアップフォルダ（Win+R → `shell:startup`）に入れます。
  bat 本体を移すとアプリのフォルダが分からなくなるので、必ずショートカットにしてください。
  ログイン直後に Tailscale がつながるまで最大 60 秒待ってから起動します

スマホから同じ LAN 内で確認する場合（Tailscale を使わない場合）：

```bash
DJANGO_ALLOWED_HOSTS=192.168.x.x python manage.py runserver 0.0.0.0:8000
```

## 画面

| URL | PC表示 | スマホ表示 |
|---|---|---|
| `/` | 最新の体組成（全9項目と前回との差）、期間指定の推移グラフ（体重＋7日平均・体脂肪率・エクササイズ時間・歩数・睡眠の合計と内訳）、ワークアウト一覧、期間のまとめ、週ごと／月ごとの比較表 | 今日（なければ最新日）の歩数・エクササイズ・睡眠（内訳つき）・安静時心拍数、体組成（全9項目）、直近7日の傾向（前の7日と比較）、日ごとの記録 |
| `/?range=30` `/?range=180` `/?range=365` | 期間のプリセット（既定は90日） | （同じ画面） |
| `/?start=2026-09-01&end=2026-11-30` | 任意の期間 | （同じ画面） |
| `/import/` | ファイルのアップロード取り込み（体組成ログ.md・Health Auto Export の zip / CSV。複数可）、ファイルごとの取り込み結果、取り込み済みデータの件数 | 「PCで開いてください」の案内のみ |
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

| モデル | 項目 | 正本 | 上書きの単位 |
|---|---|---|---|
| `BodyComposition` 体組成 | 日付、体重、BMI、体脂肪率、筋肉量、推定骨量、内臓脂肪レベル、基礎代謝、体内年齢、体水分率（日付以外は空欄可） | 体組成ログ.md | 1ユーザー1日1件 |
| `DailyHealth` 日次の健康データ | エクササイズ時間、アクティブエネルギー（kJ）、歩数、距離、登ったフライト数、スタンド時間、安静時心拍数、心拍変動、歩行心拍数平均、VO2 Max、睡眠の合計・コア・深い・REM・覚醒＋**全列の元の値（JSON）** | `HealthAutoExport-….csv` | 1ユーザー1日1件 |
| `Workout` ワークアウト | 種類、開始、終了、時間（秒）、アクティブエネルギー（kJ）、平均・最大心拍数、距離、平均速度、歩数＋**全列の元の値（JSON）** | `Workouts-….csv` | 1ユーザー・種類・開始日時で1件 |

- 旧 `Sleep`（睡眠）・`Exercise`（運動）モデルは削除し、上の `DailyHealth`・`Workout` に置き換えました
- 日次データとワークアウトは、よく使う列だけ個別のフィールドにし、**行の全列を元の文字列のまま `raw`（JSONField）にも保存**しています。後で使いたい列が増えても、取り込み直さずに `raw` から読めます
- **エネルギーは kJ で保存**し、表示するときに kcal（kJ ÷ 4.184、小数1桁）に換算します
- 記録はログインユーザーごとに分かれていて、他人の記録は表示されません

## 取り込み：体組成ログ.md

取り込み処理は **`body/importers/body_md.py`** の1か所にまとめ、次の2つから同じ関数を呼んでいます。

- PC 画面：`/import/`（ファイルをアップロード。「保存せずに確認」も可）
- コマンド：`python manage.py import_body_md ファイルパス [--user ユーザー名] [--dry-run]`

**読み取りのルール**（ファイルは AI が追記してきたもので書き方が揃っていないため、形式ごとに分岐せず1つの方法で読む）

1. 全角を半角にそろえ、`\`（エスケープ）・`` ` ``・`*` を取り除く
2. `| YYYY-MM-DD |` を含む行を探し、日付から後ろを `|` で区切る。列の順番は
   日付・体重・BMI・体脂肪率・筋肉量・推定骨量・内臓脂肪レベル・基礎代謝・体内年齢・体水分率
3. 単位（kg・%・kcal・歳）とカンマを取り除いて数値にする。「未記録」「-」は空欄

**保存のルール**

- 同じ日付が既にあれば、ファイルの内容で上書き（空欄も空欄で上書き）
- すべて空欄の行（未記録の日）は保存しない。空の行で既存の記録を消さないため
- ファイル内に同じ日付が2回あれば、後に書かれた行を採用
- 読み取れなかった行（列の数が違う、数値でない、日付が不正、値が範囲外）は飛ばし、行番号と理由を表示

`samples/体組成ログ_サンプル.md` に、両方の形式・エスケープ・未記録・書き間違い・重複を含む例があります。

## 取り込み：Health Auto Export（日次データ・ワークアウト）

取り込み処理は **`body/importers/health_export.py`** にまとめ、次の2つから同じ関数を呼んでいます。

- PC 画面：`/import/`（体組成ログ.md と同じ画面。ファイルの種類は `body/importers/dispatch.py` が判別）
- コマンド：`python manage.py import_health_export ファイルパス… [--user ユーザー名] [--dry-run]`

**手順**

1. iPhone の Health Auto Export でエクスポートし、zip を PC に保存する（リポジトリの外、または `private/` に置く）
2. `/import/` で zip をそのまま選ぶ（中の CSV を単体で選んでもよい。複数選択可）
3. まず「保存せずに確認」で件数と読み取れなかった行を確かめ、問題なければ保存する

**対象ファイル**（ファイル名の先頭で判別。zip の中のフォルダ構成は問わない）

| ファイル | 内容 | 上書きの単位 |
|---|---|---|
| `HealthAutoExport-YYYY-MM-DD-YYYY-MM-DD.csv` | 日次データ（1日1行） | 日付 |
| `Workouts-YYYYMMDD_HHMMSS-YYYYMMDD_HHMMSS.csv` | ワークアウト（1回1行） | 種類＋開始日時 |

心拍数の詳細（`屋外 ラン-心拍数-….csv`）、ルート（`.gpx`）など、ほかのファイルは無視します（件数は結果画面に表示）。

**読み取りのルール**

- 列は位置ではなく**列名**で探します。アプリの設定で列が増減・並べ替えされても読めます。知らない列は無視（`raw` には残る）、必要な列が無ければ空欄
- 空欄は NULL。値が出ない列（心血管回復など）があっても止まりません
- 小数は項目ごとの桁に丸めて保存します（例：睡眠 `7.22695166233513` → `7.23`）
- UTF-8（BOM 付き可）。日時はタイムゾーンなしで出力されるので、`TIME_ZONE`（Asia/Tokyo）の時刻として扱います
- 数値でない値・読めない日時がある行は飛ばし、行番号と理由を表示します
- ファイル内に同じ日付（同じワークアウト）が2回あれば、後の行を採用します

**日付の扱い**

- **睡眠の日付は CSV の「日付/時間」の日付をそのまま使います**。アプリ側で「起床日」「就寝日」などに日付をずらしません（Health Auto Export が集計した日のまま）
- エクスポートの**最終日は途中のデータ**です（例：午前中にエクスポートすると歩数が少ない）。次回の取り込みで上書きされる前提で、そのまま保存します。結果画面にもその旨を表示します

**健康データをリポジトリに入れない**

実物のエクスポートは健康データなのでコミットしません。`.gitignore` に `HealthAutoExport-*.csv`、`Workouts-*.csv`、`*.gpx`、`*.zip`、`*-心拍数-*.csv`、`体組成ログ.md`、`private/`、`exports/` を入れています。
テスト用の `body/tests/fixtures/health/` だけは例外で、**実物と同じ列名・架空の値**の CSV を置いています。

## 認証

`settings.py` の `LoginRequiredMiddleware`（Django 5.1 以降の標準機能）で、**全画面をログイン必須**にしています。
ビューごとに `@login_required` を付ける方式と違い、新しく足したビューで付け忘れることがありません。ログインは30日間有効です。

## テスト

```bash
python manage.py test body
```

端末判定（User-Agent・手動切替・cookie・Vary ヘッダー）、ログイン必須、表示専用（入力画面が無いこと・管理画面が読み取り専用）、一意制約、集計、他ユーザーの記録の保護、サンプルデータ生成に加えて、

- 体組成ログ：表形式・箇条書き形式・未記録・エスケープ・全角・重複日付の上書き・読み取れない行
- Health Auto Export：zip と単体 CSV、列の順番の違い、知らない列、足りない列、空欄、BOM 付き、日付／種類＋開始日時での上書き、ファイル内の重複、読み取れない行、kJ→kcal 換算、対象外ファイルの無視
- 画面（複数ファイル・保存せずに確認）とコマンドの両方から同じ処理が呼ばれること

を確認しています。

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
