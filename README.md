# pulp

ドキュメント（PDF/PPTX/DOCX/XLSX）をPDFに変換し、SQLiteに取り込んでembeddingで意味検索する。

## 特徴

- **PDF変換一本化** — 全形式をLibreOffice→PDFに変換してからテキスト抽出。ページ番号がPDFと完全一致し、画像・ハイライト・リンクが自然に連動
- **ハイブリッド検索** — ベクトル類似度（multilingual-e5-small + sqlite-vec）と全文検索（FTS5）をRRF（Reciprocal Rank Fusion）で統合
- **HTMLレポート** — 検索結果をページ画像付きでブラウザ表示。前後ページナビゲーション、クエリ語ハイライト、元ファイルリンク
- **品質スコア** — 取り込み時にページごとの品質を自動計算

## 前提条件

- Python 3.10+
- [LibreOffice](https://www.libreoffice.org/)（非PDFファイルの変換に必須）

## 制限事項

- **対応形式**: PDF, PPTX, DOCX, XLSX のみ。それ以外のファイルは無視される
- **ページ数上限**: PDF変換後1000ページを超えるファイルはスキップされる（`MAX_INGEST_PAGES=1000`）
- **LibreOffice必須**: PPTX/DOCX/XLSXの取り込みにはLibreOfficeが必要。インストールされていない場合、PDFのみ取り込み可能
- **重複チェック**: 同一ファイル（SHA-256ハッシュで判定）は重複取り込みしない
- **低品質ページ**: テキストが極端に短い・文字化けしているページは取り込み時に自動スキップされる

## 内部パラメータ

### 取り込み

| パラメータ | 値 | 説明 |
|-----------|-----|------|
| `MAX_INGEST_PAGES` | 1000 | PDF変換後のページ数上限。超えるとスキップ |
| 品質スコア閾値 | 0.3 | これ未満のページは取り込まない |

品質スコアは3要素の加重平均（0.0〜1.0）:
- 文字数 (30%) — 20文字未満→0、200文字以上→1
- 可読文字率 (50%) — 英数字・CJK・一般記号の割合
- 文字種の多様性 (20%) — ユニーク文字数 / 総文字数

### 検索

| パラメータ | 値 | 説明 |
|-----------|-----|------|
| `limit` | 5 | デフォルトの検索結果件数（`--limit` で変更可） |
| `K` | 60 | RRFの定数。大きいほど順位差の影響が小さい |
| `MAX_PER_DOC` | 3 | 1ドキュメントから表示する最大ページ数 |
| 両方ヒットブースト | ×1.5 | ベクトル検索とFTS両方にヒットしたページのスコアを1.5倍 |
| 足切り | トップの30% | トップスコアの30%未満の結果は除外 |
| `candidate_limit` | `max(limit*5, 30)` | ベクトル/FTSそれぞれの候補取得数 |

検索結果はドキュメント単位でグルーピングされる。ドキュメントの順位は最高スコアのページで決まり、その中でページがスコア降順に並ぶ。

## セットアップ

```bash
git clone <repo-url>
cd pulp
pip install -e .
```

初回のembedding計算時にモデル（multilingual-e5-small, 約100MB）が自動ダウンロードされる。

## 使い方

```bash
# 初期化
pulp init

# ドキュメントの取り込み
pulp ingest docs/
pulp ingest report.pdf
pulp ingest docs/ --no-images

# 検索
pulp search "政府相互運用性フレームワーク"
pulp search "フォローアップの実施" --limit 10

# 管理
pulp list
pulp info 1
pulp remove 1
pulp quality

# embeddingサーバー（検索高速化）
pulp serve
```

## コマンド一覧

| コマンド | 説明 |
|---------|------|
| `init` | データベースを初期化（`--reset` で全削除して再作成） |
| `ingest <path>` | ファイル/ディレクトリを一括取り込み（`--no-images` で画像スキップ） |
| `search <query>` | 意味検索（`--limit N`, `--no-browser`） |
| `list` | 取り込み済みドキュメント一覧 |
| `info <doc_id>` | ドキュメント詳細 |
| `quality` | 低品質ページ一覧（`--threshold` で閾値変更） |
| `serve` | embeddingサーバー起動（`--port` でポート変更） |
| `remove <doc_id>` | ドキュメントとページを削除 |

## 対応形式

| 形式 | テキスト抽出 | ページ画像 |
|------|------------|-----------|
| PDF | pdfminer.six（直接） | PyMuPDF直接レンダリング |
| PPTX | LibreOffice→PDF→pdfminer | LibreOffice→PDF→PyMuPDF |
| DOCX | LibreOffice→PDF→pdfminer | LibreOffice→PDF→PyMuPDF |
| XLSX | LibreOffice→PDF→pdfminer | LibreOffice→PDF→PyMuPDF |

## ディレクトリ構成

```
$PULP_ROOT/
├── pulp.db                     # メインDB（テキスト・embedding・メタデータ）
└── .pulp/
    ├── converted/              # LibreOfficeで変換されたPDF
    ├── highlighted/            # 検索語ハイライト付きPDFコピー（キャッシュ）
    ├── images/                 # ページ画像（サムネイルPNG、幅600px）
    └── search_<query>.html     # 検索結果HTMLレポート
```

## 設定

| 環境変数 | 説明 | デフォルト |
|---------|------|-----------|
| `PULP_ROOT` | ルートディレクトリ | カレントディレクトリ |

## 技術スタック

- Python 3.10+
- SQLite + [sqlite-vec](https://github.com/asg017/sqlite-vec)
- [sentence-transformers](https://www.sbert.net/)（multilingual-e5-small, 384次元）
- [PyMuPDF](https://pymupdf.readthedocs.io/)（PDF→PNG画像レンダリング）
- pdfminer.six
- LibreOffice（非PDFファイルの変換）
