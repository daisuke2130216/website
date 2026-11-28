# ServiceDesk Insight

Django で作った IT サービスデスク（ヘルプデスク）運用ダッシュボードです。
チケットの起票・解決の推移、SLA 達成率、バックログ、担当者別の実績を 1 画面で確認できます。
データは `seed_demo` コマンドで生成する架空のデモデータです。

## 画面

| 画面 | URL | 内容 |
|---|---|---|
| ダッシュボード | `/` | KPI（SLA達成率・起票/解決数・バックログ・解決時間・初回応答・満足度）、推移グラフ、カテゴリ別、チーム別SLA、曜日×時間帯ヒートマップ、受付チャネル、要対応チケット、担当者別実績 |
| チケット一覧 | `/tickets/` | キーワード・ステータス・優先度・カテゴリ・チーム・SLA で絞り込み、並べ替え、ページ送り、CSV ダウンロード（Excel で開ける BOM 付き UTF-8） |
| チケット詳細 | `/tickets/INC-000123/` | SLA の消化状況、対応履歴タイムライン、同じ依頼者の最近のチケット |
| API | `/api/summary/?days=30&team=infrastructure` | ダッシュボードと同じ集計を JSON で返す |
| 管理画面 | `/admin/` | Django admin（データの登録・編集） |

ダッシュボードは期間（7/30/90/180 日）とチームで切り替えられます。どの指標も「直前の同じ長さの期間」と比較します。

## 起動方法

Python 3.12 以上。

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py seed_demo          # 1 年分のデモデータ（約 6,000 件）を生成
python manage.py createsuperuser    # 管理画面を使う場合
python manage.py runserver
```

http://127.0.0.1:8000/ を開きます。

`seed_demo` は既存データを置き換えます。`--seed` で別のデータセット、`--days` で期間を変えられます（同じ seed なら同じデータ）。
データは実行時点を基準に生成するので、日が経ったら再実行すると「今日」までのデータになります。

## テスト

```bash
python manage.py test helpdesk
```

## 指標の定義

正本は `helpdesk/services.py` の先頭コメントです。

| 指標 | 定義 |
|---|---|
| SLA達成率 | 期間内に解決したチケットのうち、SLA 期限内に解決した割合。目標 90% |
| 起票数 / 解決数 | 期間内に起票 / 解決されたチケット数 |
| 未解決バックログ | 期間末時点で未解決のチケット数 |
| 解決時間 | 期間内に解決したチケットの、起票から解決までの時間の中央値 |
| 初回応答 | 期間内に起票したチケットの、起票から初回応答までの時間の中央値 |
| 満足度 | 期間内に解決したチケットの満足度（1〜5）の平均 |

SLA 期限は起票日時 + 優先度ごとの目標時間（P1: 4 時間 / P2: 24 時間 / P3: 72 時間 / P4: 120 時間、暦時間）。
目標時間は `helpdesk/models.py` の `SLA_TARGET_HOURS` で変更できます（変更後に起票されたチケット、または優先度を変えたチケットから反映）。

## 構成

```
config/                 Django 設定（環境変数で本番/開発を切替）
helpdesk/
  models.py             Team / Agent / Category / Ticket / TicketEvent
  services.py           集計ロジック（画面・API・テストで共通）
  views.py, forms.py    画面、絞り込み、CSV
  templatetags/         表示用フィルタ（時間表示、スパークライン SVG など）
  management/commands/seed_demo.py   デモデータ生成
  tests/                モデル・集計・画面・データ生成のテスト
templates/              HTML テンプレート
static/                 CSS / JS / Chart.js（CDN 不要で動くよう同梱）
```

### 設計上の判断

- **集計は `services.py` に集約**：HTML・JSON API・テストが同じ関数を使うので、画面と API の数値がずれない。
- **SLA 期限はチケットに保存**：期限を毎回 SQL で計算せず、`resolved_at <= sla_due_at` の比較だけで集計できる。
- **デモデータは営業時間で処理が進む**：P1 以外は平日 9〜18 時のみ作業が進むため、金曜夕方の起票が SLA を落とす・週末にバックログが溜まる、といった実際の傾向が出る。2 週間前にネットワーク障害による問い合わせ急増も入れている。
- **グラフの色**：カテゴリ色は色覚多様性に配慮した検証済みの順序（青・橙・緑青・黄）、量は単一色相の濃淡、状態（達成/注意/要改善）は色だけでなくアイコンとラベルでも表示。各グラフに「表で見る」を用意。
- **ライト/ダークテーマ**：OS 設定に追従し、右上のボタンで切替（ブラウザに保存）。

## 本番運用

```bash
export DJANGO_DEBUG=false
export DJANGO_SECRET_KEY='<十分に長いランダム文字列>'
export DJANGO_ALLOWED_HOSTS=desk.example.com
python manage.py collectstatic --noinput
gunicorn config.wsgi   # など任意の WSGI サーバー
```

静的ファイルは WhiteNoise が配信します。HTTPS 関連は `DJANGO_SECURE_SSL_REDIRECT`、`DJANGO_HSTS_SECONDS`、`DJANGO_BEHIND_PROXY`、`DJANGO_CSRF_TRUSTED_ORIGINS` で設定します（`config/settings.py` 冒頭参照）。
