# AMM アニメマンガマスター

アニメ化原作と完結マンガに絞ったKindleセール情報サイト。静的サイトなのでサーバー代ゼロ・落ちにくい構成です。

## フォルダ構成

```
config.json            サイト名・URL・アソシエイトタグ・連絡先
data/works.json        作品データ（作品ページの元。アニメ情報もここ）
data/sales.json        セール情報（毎週ここに追加）
content/articles/*.md  読みもの記事（Markdown）
content/pages/*.md     運営者情報・プライバシーポリシー・お問い合わせ
static/                CSS・JS・ロゴ
build.py               public/ にサイトを書き出す
```

## 🗓 週1ルーティン（30分目安）

1. **Amazonのセール会場を見る**（Kindleストアのセール・キャンペーン一覧）
2. 掲載作品が対象のセールを見つけたら、`data/sales.json` に1件追加：

```json
{
  "id": "2026-12-kodansha-winter",
  "type": "point",
  "title": "講談社 冬のポイント還元フェア",
  "start": "2026-12-12",
  "end": "2026-12-25",
  "works": ["sidonia", "seitokai-ana"],
  "url": "https://www.amazon.co.jp/（セール会場ページのURL）",
  "comment": "自分の言葉での解説（どの作品が対象か、どんな人向けか）",
  "checked": "2026-12-12"
}
```

3. アニメの新情報があれば `data/works.json` の `anime` に1行追加（出典URL付き）
4. GitHubで保存（Commit）→ 数分で自動公開

- `type`：daily / monthly / campaign / point / free / bulk / coupon
- `format`（省略可）：kindle（省略時）/ paper（紙版のセール）/ both（紙・電子どちらも対象）。paper / both にすると「紙版」「紙・電子」バッジが付きます
- `works` に入れた作品のページに自動で表示され、終了後は「過去のセール記録」として自動的に残ります
- 毎日 0:05 に自動で再ビルドされるので、終了処理は放っておいてOK
- `sample: true` の行は本番に出ません（サンプルは本物を入れたら削除してOK）

## 作品を追加するとき

`data/works.json` に1件追加。`slug` は英数字とハイフン（URLになります）。
`status` は「完結」なら完結タグが自動で付き、`anime` が1件でもあればアニメ化タグが付きます。
`amazon_url` を空にすると、Amazonの「作品名＋Kindle」検索ページへのリンクになります（商品ページURLを入れればそちらを優先）。
`paper_note` は作品ページの「紙で揃えたい人へ」欄の文章、`paper_url` は紙版ボタンのリンク先です（空なら「作品名＋本」の検索ページ）。

## 公開までの手順

1. 独自ドメインを取得（例：`amm-anime.com`）。**ドメインに「amazon」やその綴り違いは使えません**
2. GitHubに新しいリポジトリを作り、このフォルダ一式をアップロード（`.github` フォルダも忘れずに）
3. Settings → Pages → Source を「GitHub Actions」に。Custom domain に取得したドメインを設定
4. `config.json` の `base_url` と `contact_email` を書き換えて保存

ローカル確認：`pip install markdown` → `python build.py --preview` → `public/index.html` を開く

## アニメの映像作品（Blu-ray・DVD・Prime Video）

`anime` が1件でもある作品には、作品ページに「アニメの映像作品を観たい人へ」欄が自動で出ます（Blu-ray・DVD検索とPrime Video検索へのリンク）。
- 検索語を変えたい：`"video_keyword": "映画 聲の形"`
- 特定の商品を並べたい：`"videos": [{"label": "映画 聲の形 Blu-ray", "url": "https://www.amazon.co.jp/dp/XXXX"}]`
- 説明文を変えたい：`"video_note": "（文章）"`
- 欄を出したくない：`"no_video": true`
- アニメではなく実写映画・ドラマだけの作品：`"live_action_only": true`（「アニメ化」タグを付けず、見出しを「映像化情報」にします）

## 記事と作品のひも付け

`data/article_links.json` に「記事のslug: [作品のslug]」を1行足すと、作品ページに「この作品の記事」、記事ページに「この記事の作品」が表示されます。
（記事の front matter に `works: [golden-kamuy]` と書いても同じです）

## 記事内のAmazonリンク

記事（.md）に `[文字](https://www.amazon.co.jp/...)` の形でAmazonのリンクを書くと、ビルド時にアソシエイトタグと `rel="sponsored"` が自動で付きます。リンクの近くに「※アフィリエイトリンクです」と添えてください。
URLは `?` 以降の余計な部分（ref=、gclid= など）を削ってから貼るのがおすすめです。

## アソシエイト承認後

`config.json` の `associate_tag` にトラッキングID（例 `xxxx-22`）を入れて保存。全リンクに自動でタグが付きます。

## 規約まわりのチェックリスト

- [ ] サイト名・ドメインに「Amazon」を入れない
- [ ] 開示文と広告表記（全ページに自動挿入済み）
- [ ] 価格を手入力で載せない／Amazonの画像・説明文をコピーしない
- [ ] Amazonのページをスクレイピングしない
- [ ] コメント・作品紹介は必ず自分の言葉で
- [ ] SNSの有料広告からAmazonリンクへ誘導しない
- [ ] サイトを止めない（ドメインの自動更新ON）
