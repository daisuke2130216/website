# BodyLog（体づくりダッシュボード）

体組成・運動・睡眠の推移を見る Django アプリです（**表示専用**）。
**同じビュー・同じデータから、PC用とスマホ用のテンプレートを作り分ける**方法の学習を目的にしています。

## 表示専用にした理由

記録の正本は、アプリの外にあるファイル（体組成は Google ドライブの「体組成ログ.md」）です。
アプリでも入力・編集できると、ファイルとアプリの2か所に正本ができ、どちらが正しいか分からなくなります。
そのため**正本を1つにする**ことを優先し、アプリは「ファイルを取り込んで表示するだけ」にしました。

- 記録の入力・編集・削除画面（旧 `/record/`）は削除しました
- 管理画面も閲覧と削除のみ（追加・編集は不可）
- 値を直したいときはファイルを直して取り込み直します。同じ日付は**ファイルの内容で上書き**されるので、何度取り込んでも結果は同じです

## 起動方法

Python 3.12 以上（Django 5.2）。

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_sample --password 'お好きなパスワード'   # ユーザー demo と180日分の仮データ
python manage.py import_body_md samples/体組成ログ_サンプル.md --user demo   # 取り込みの動作確認（任意）
python manage.py runserver
```

http://127.0.0.1:8000/ を開き、`demo` / 指定したパスワードでログインします。

- `--password` を省略すると、新規ユーザーにはランダムなパスワードを作って表示します
- `--user taro` で別ユーザー、`--days 60` で日数、`--seed 2` で別パターンのデータ
- 指定ユーザーの記録は作り直されます（他のユーザーの記録はそのまま）
- 本番のデータは仮データではなく、下の「体組成ログの取り込み」で入れます
- 管理画面を使う場合は `python manage.py createsuperuser`

スマホから同じ LAN 内で確認する場合：

```bash
DJANGO_ALLOWED_HOSTS=192.168.x.x python manage.py runserver 0.0.0.0:8000
```

## 画面

| URL | PC表示 | スマホ表示 |
|---|---|---|
| `/` | 最新の体組成（全9項目と前回との差）、期間指定の推移グラフ4種（体重＋7日平均・体脂肪率・運動時間（種類別）・睡眠時間）、期間のまとめ、週ごと／月ごとの比較表 | 今日の体組成（全9項目）・睡眠・運動、直近7日の傾向（前の7日と比較）、日ごとの記録 |
| `/?range=30` `/?range=180` `/?range=365` | 期間のプリセット（既定は90日） | （同じ画面） |
| `/?start=2026-09-01&end=2026-11-30` | 任意の期間 | （同じ画面） |
| `/import/` | 体組成ログ.md のアップロード取り込み、取り込み結果（件数・読み取れなかった行） | 「PCで開いてください」の案内のみ |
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

| モデル | 項目 | 正本・更新方法 |
|---|---|---|
| `BodyComposition` 体組成（1ユーザー1日1件） | 日付、体重kg、BMI、体脂肪率%、筋肉量kg、推定骨量kg、内臓脂肪レベル、基礎代謝kcal、体内年齢、体水分率%（日付以外は空欄可） | 体組成ログ.md を取り込む |
| `Sleep` 睡眠（1ユーザー1日1件） | 日付（起床日）、睡眠時間 | 次の段階で Health Auto Export の CSV に合わせて作り直す予定（今は仮データのみ） |
| `Exercise` 運動 | 日付、種類、時間（分）、距離 | 同上 |

記録はログインユーザーごとに分かれていて、他人の記録は表示されません。

## 体組成ログの取り込み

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

## 認証

`settings.py` の `LoginRequiredMiddleware`（Django 5.1 以降の標準機能）で、**全画面をログイン必須**にしています。
ビューごとに `@login_required` を付ける方式と違い、新しく足したビューで付け忘れることがありません。ログインは30日間有効です。

## テスト

```bash
python manage.py test body
```

端末判定（User-Agent・手動切替・cookie・Vary ヘッダー）、ログイン必須、表示専用（入力画面が無いこと・管理画面が読み取り専用）、1日1件の制約、集計、体組成ログの取り込み（表形式・箇条書き形式・未記録・エスケープ・全角・重複日付の上書き・読み取れない行・画面とコマンドの両方）、他ユーザーの記録の保護、サンプルデータ生成を確認しています。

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
