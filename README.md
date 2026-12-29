# ENT×High IF論文監視システム v1

PubMed新着から高インパクト誌の論文を取得し、LLMで耳鼻咽喉科・頭頸部外科向けに分類して、Notion DBへ保存し、1枚HTML Digestを生成してLINEへ通知するMVPです。

## できること

- PubMed E-utilitiesで直近期間の論文を取得
- `config/journals_if.csv` の20誌MVPでIFフィルタ
- GeminiでENT関連度、臨床インパクト、推奨度をJSON分類
- PMIDをキーにNotion DB重複を除外
- `outputs/digest_YYYY-MM-DD.html` を生成
- `docs/index.html` を最新Digestへ更新
- LINE Messaging APIで固定URLと必読Top3を通知

## 鼻・副鼻腔版

毎週、全領域版に掲載した鼻科論文と、鼻科専用のPubMed検索から得た論文を一つにまとめます。同じLINEメッセージに「鼻・副鼻腔だけ読む（合計本数・独自検索の追加本数）」とリンクを併記します。再登録は不要です。全領域版とNotionへの保存条件は変えません。

- **収集**　`config/rhinology.yaml` の検索語で、雑誌やIFを限定せずにタイトルと抄録を検索します。鼻科専門誌をORで加え、[PubMed登録日（crdt）](https://pubmed.ncbi.nlm.nih.gov/help/#crdt)で当日を含む直近10日間を検索します。最大500件を取得し、取得数が検索件数に満たないときは紙面に表示します。
- **選別**　`scripts/rhinology.py` でタイトルの鼻科用語、または抄録に繰り返し現れる主要な鼻科用語を確認します。独自検索では一部の動物研究、コメントや訂正記事などを除きます。全領域版では従来の鼻科分類、タイトル、日本語要約の判定を使い、両方に含まれる論文は元の要約を優先します。
- **重複**　PMID、DOI、十分に長いタイトルの正規化結果を照合します。今週分内の重複と直近35日間の鼻版に掲載した論文を除きます。過去の号を保持するには `docs/rhinology_YYYY-MM-DD.html` を残してください。
- **要約**　追加分は抄録のある臨床試験、レビュー、手術研究などを優先し、既存のGeminiで最大8本を追加要約します。上限は `max_new_summaries` です。0にすると全ての追加分が分野別一覧に入ります。
- **分野別の日本語解説**　3行要約を付けなかった論文には、対象や研究の問いを1文で添えます。抄録がない場合は「表題から」と表示します。既存のGeminiに12本単位で問い合わせ、PMIDで照合します。未取得の論文だけを1回再試行します。3行要約と短い解説の両方でAPI利用が発生します。
- **障害時**　追加要約でエラーが起きたら、未要約分を分野別一覧に載せます。解説の取得にも失敗した場合は取得できなかった旨を示し、タイトルとPubMedへのリンクを残します。独自検索が失敗した場合はその旨と全領域版の該当論文を表示します。鼻版自体が生成できなかった場合は全領域版だけを通知します。
- **配信**　固定URLは `DIGEST_BASE_URL` 直下の `rhinology.html` です。各号には同日号の全領域版と直近4号へのリンクがあります。LINEのURLの `?week=YYYY-MM-DD` は公開待ちの判定用です。公開が遅れている間は15秒ごとに最大3分、最新版を再確認します。

## 必要なSecrets

GitHub Actions Secrets、またはローカルの `.env` に以下を設定してください。

```env
NOTION_TOKEN=secret_xxxxxxxxxxxx
NOTION_DATABASE_ID=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
GEMINI_API_KEY=xxxxxxxxxxxx
GEMINI_MODEL=gemini-2.5-flash
LINE_CHANNEL_TOKEN=xxxxxxxxxxxx
DIGEST_BASE_URL=https://your-username.github.io/paper-monitor
DIGEST_OUTPUT_DIR=outputs/
TZ=Asia/Tokyo
NCBI_API_KEY=xxxxxxxxxxxx
```

`NCBI_API_KEY` は任意です。無くても動きます。

`LINE_CHANNEL_TOKEN` はLINE DevelopersのMessaging APIチャネルで発行する長期チャネルアクセストークンです。通知は送信先ID不要のbroadcastで送ります。broadcastは、そのLINE公式アカウントを友だち追加しているユーザー全員に届きます。

## Notion DBに必要なプロパティ

Notion側で以下の列を作ってください。プロパティ名が違うと保存時にエラーになります。

| 名前 | 型 |
|---|---|
| Title | title |
| PMID | text |
| DOI | text |
| URL | url |
| Journal | text |
| IF | number |
| Tier | select: IF50, IF10 |
| Published Date | date |
| ENT relevance | select |
| Category | select |
| Clinical Impact | select |
| Recommendation | select |
| Japanese Summary | rich_text |
| Why Important | rich_text |
| Read Status | select: 未読, 既読 |

`Read Status` はこのMVPでは未設定です。あとでNotion側の運用に合わせて追加できます。

## Notion AIに貼るDB作成プロンプト

以下をNotion AIに貼って、論文保存用データベースを作ってください。

```text
耳鼻咽喉科・頭頸部外科向けの「ENT High IF Paper Monitor」というフルページデータベースを作成してください。

目的:
PubMedから自動取得した高インパクト論文を保存し、PMIDで重複管理し、読む優先度と臨床的重要性を一覧できるようにする。

データベースのプロパティ:
- Title: タイトル型。論文タイトルを入れる。
- PMID: テキスト型。PubMed IDを入れる。重複確認に使うので必須。
- DOI: テキスト型。
- URL: URL型。論文ページまたはdoi.orgリンクを入れる。
- Journal: テキスト型。
- IF: 数値型。Impact Factorを入れる。
- Tier: セレクト型。選択肢は IF50, IF10。
- Published Date: 日付型。
- ENT relevance: セレクト型。選択肢は high, middle, low。
- Category: セレクト型。選択肢は head_neck_oncology, rhinology, allergy, airway, hearing, vestibular, dysphagia, microbiome, AI, thyroid, salivary, other。
- Clinical Impact: セレクト型。選択肢は high, middle, low。
- Recommendation: セレクト型。選択肢は 必読, 要約保存, スキップ。
- Japanese Summary: テキスト型またはリッチテキスト型。日本語3行要約を入れる。
- Why Important: テキスト型またはリッチテキスト型。耳鼻咽喉科医にとって重要な理由を入れる。
- Read Status: セレクト型。選択肢は 未読, 既読, 保留。

ビュー:
1. 今週の必読: Recommendation が 必読 のものを上に表示。Published Date の降順。
2. 未読: Read Status が 未読 または空のものを表示。
3. Head & Neck: Category が head_neck_oncology, thyroid, salivary のものを表示。
4. 鼻・アレルギー・気道: Category が rhinology, allergy, airway のものを表示。
5. AI・画像・Microbiome: Category が AI または microbiome のものを表示。

注意:
外部連携から保存するため、プロパティ名は上記と完全一致にしてください。英字の大文字小文字、半角スペースも変えないでください。
```

## ローカル実行

```bash
cd paper-monitor
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python main.py
```

## GitHub Pages設定

1. GitHubのリポジトリ設定で Pages を開く
2. Sourceを `Deploy from a branch` にする
3. Branchを `main`、フォルダを `/docs` にする
4. `DIGEST_BASE_URL` に Pages のURLを入れる

固定URL `${DIGEST_BASE_URL}/index.html` が常に最新Digestを指します。

## 設定変更

- 対象誌は `config/journals_if.csv` に追加します。
- ENTキーワードや取得期間は `config/keywords.yaml` で調整します。
- 取得件数上限は `max_results` です。

## トラブルシュート

### Notion保存でエラーになる

DBのプロパティ名と型を確認してください。特に `PMID` は text、`Title` は title が必要です。

Notion APIのタイムアウトや一時的なサーバーエラーは最大3回まで自動再試行します。保存できない論文が残ってもDigest生成とLINE通知は継続し、LINE本文にNotion保存失敗件数を表示します。

### LLM JSONパースに失敗する

最大2回リトライします。それでも失敗した場合はログにPMIDと原因が残ります。抄録が極端に長い場合は先頭6000文字だけ送っています。

### Digestは生成されるがLINEが来ない

`LINE_CHANNEL_TOKEN` を確認してください。broadcast送信なので `LINE_TO_ID` は不要です。LINE公式アカウントを友だち追加していない端末には届きません。

### PubMed取得が少ない

`config/keywords.yaml` のキーワード、または `config/journals_if.csv` のjournal名をPubMed表記に合わせてください。このMVPは簡易正規化のみで照合します。

## メモ

- APIキーやトークンはコードに直書きしません。
- GeminiにはHTMLを直接作らせず、JSON分類だけを担当させます。
- 重複除外はPMIDで行います。
- `outputs/` は生成物置き場なのでGit管理から外しています。
