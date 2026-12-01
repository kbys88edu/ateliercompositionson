# フランス語版サイト 集客のための作り替え Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** フランス語版サイトを「制作の悩みに答える → 無料の初回相談（30分）」へ導く構成に作り替え、予約枠がなくてもフォームで直接申し込めるようにする。

**Architecture:** 静的サイト（GitHub Pages）。既存の `fr-site.css` の部品（`fr-section`, `fr-shell`, `fr-section__header`, `fr-outcomes`/`fr-outcome`, `fr-offers`, `fr-works`/`fr-work`, `fr-form`）を組み替え、新しい CSS 部品は最小限にする。申し込みの種類は URL の `?offer=` とフォームの選択項目から隠し項目 `offer` に入り、GA4 の `offer` パラメーターと一致させる。

**Tech Stack:** HTML / CSS / vanilla JS、Formspree、Calendly（クリック後に読み込み）、GA4（`fr-tracking.js`）、Python unittest（`tests/`）、Node（計測テストのハーネス）、Playwright（表示確認）。

**Spec:** `docs/superpowers/specs/2026-12-01-fr-site-acquisition-redesign-design.md`

## Global Constraints

- 日本語ページ（`ja/`）とその CSS/JS の日本語向け部分は一切変更しない。
- 料金は変えない: `70€ / 60 min`、`29€`、`19€`。国による料金調整の一文を残す。
- 写真は変えない・増やさない。導入部は `images/hero-collage2.png` のまま。講師欄は既存の `images/hero-atelier-documentary.webp` を使う（`experience` から移す）。
- AI 生成画像・ストック写真・架空の受講者の声・誇張表現・カウントダウンは使わない。
- フランス語は vouvoiement、落ち着いた書き言葉。
- 無料相談の事実: 30分、Zoom、1人1回限り、楽譜・音源は当日のセッションで一緒に見る（事前送付不要）、フランス語で行う。返信日数は書かない。
- Calendly `https://calendly.com/acs_trial/trial_acs` は無料相談用。クリックするまで読み込まない。
- Formspree の送信先 `https://formspree.io/f/mbdbpqrj` を維持。
- offer の対応（全ファイル共通）:

  | URL `?offer=` / 選択値 | 隠し項目・GA4 の `offer` |
  |---|---|
  | `free-consultation` | `free_consultation` |
  | `individual-session` | `individual_session_70` |
  | `mini-feedback` | `mini_feedback_29` |

  `free-contact` / `free_contact` は廃止（`free-contact` が URL に来た場合は `free_consultation` として扱う）。
- GA4 のイベント名9つ（`click_primary_cta`, `click_secondary_cta`, `view_offer`, `begin_booking`, `submit_booking`, `request_feedback`, `click_gumroad`, `download_sample`, `play_work`）と共通パラメーター（`locale`, `page_type`, `offer`, `cta_position`, `traffic_source`）を維持。
- テストのベースライン: 作業前の失敗29件（一覧は `python3 -m pytest -q tests | grep FAILED` で取得し、各タスク開始前に `/tmp` ではなくスクラッチに保存）。各タスク後、失敗は29件以下で、新しい失敗が増えていないこと。
- `tests/__pycache__` の変更・生成物はコミットしない。

## Review Focus

1. **クエリなしで予約ページを開く** → 隠し項目 `offer` は `free_consultation`、選択項目は「Premier échange gratuit」が選ばれている。（Task 1 のテストで固定）
2. **古いリンク `?offer=free-contact` で来る**（外部や検索結果に残った URL）→ 無料相談として扱われる。（Task 1）
3. **JavaScript が動かない環境でフォームを送る** → 隠し項目の既定値 `free_consultation` と選択項目の値がそのまま Formspree に届く（JS に頼らず意味が通る）。（Task 1：選択項目に `name="request_type"` を持たせる）
4. **スマートフォン幅（390px）** → トップ・予約ページで横スクロールが出ない、主ボタンが画面幅で押せる。（Task 4 の表示確認）
5. **古いアンカー `index.html#resultats` に来る**（ヘッダーの旧リンクや外部リンク）→ ページは表示され、新しいヘッダーは旧アンカーを指さない。（Task 2 のテスト）

---

## File Structure

| ファイル | 役割 | タスク |
|---|---|---|
| `fr/booking.html` | 無料相談のフォームを主役にした予約ページ | 1 |
| `assets/js/fr-site.js` | `?offer=` とフォーム選択から隠し項目 `offer` を決める | 1 |
| `assets/js/fr-tracking.js` | Calendly 由来の `offer` を `free_consultation` に、フォーム既定値を変更 | 1 |
| `fr/index.html` | 新しい8セクション構成のトップページ（FAQ の JSON-LD を含む） | 2 |
| `assets/css/fr-site.css` | 新セクション用の最小限の追加（講師欄、悩み一覧、FAQ） | 2 |
| `assets/js/acs-header.js` | フランス語設定のメニューと相談ボタンのみ | 2 |
| `fr/composition-lesson.html` ほか個別3ページ | 申し込みボタンを無料相談に、予約枠の一文 | 3 |
| `tests/test_fr_restructure.py`, `tests/test_public_site_final.py`, `tests/test_design_system.py` | 新構成に合わせたフランス語版の契約 | 1–3 |
| `docs/superpowers/plans/…`（本書） | 計画 | — |

---

### Task 1: 予約ページをフォーム主役にし、申し込みの種類を揃える

**Files:**
- Modify: `fr/booking.html`
- Modify: `assets/js/fr-site.js`（`applyOfferFromQuery` 周辺、約130–146行）
- Modify: `assets/js/fr-tracking.js`（Calendly の `submit_booking` 約120–130行、`acs:form-success` の既定値）
- Test: `tests/test_fr_restructure.py`（`FrenchBookingContractTests` 相当のテスト群）

**Interfaces:**
- Produces: 予約ページのアンカー `#contact-form`（フォーム）と `#reservation`（Calendly 欄）。他ページはこの2つと `?offer=` の3値だけを使う。
- Produces: フォームの項目名 `request_type`（値は `free-consultation` / `individual-session` / `mini-feedback`）、隠し項目 `offer`（既定値 `free_consultation`）、`language`（hidden、値 `francais`）。

- [ ] **Step 1: ベースラインの失敗一覧を保存**

Run: `python3 -m pytest -q tests 2>&1 | grep FAILED | sort > <scratchpad>/baseline_failures.txt; wc -l <scratchpad>/baseline_failures.txt`
Expected: `29`

- [ ] **Step 2: 失敗するテストを書く（既存テストの置き換え）**

`tests/test_fr_restructure.py` の次のテストを書き換える:

```python
def test_booking_is_form_first_for_free_consultation(self):
    source = html("fr/booking.html")
    h1s = [i["text"] for i in load_page("fr/booking.html").headings if i["tag"] == "h1"]
    self.assertEqual(["Demander un premier échange gratuit"], h1s)
    self.assertLess(source.index('id="contact-form"'), source.index('id="reservation"'))
    self.assertIn('name="offer" value="free_consultation"', source)
    self.assertIn("Le calendrier est souvent complet", source)
    for fact in ("30 minutes", "Zoom", "une seule fois", "en français"):
        self.assertIn(fact, source)

def test_booking_has_compact_labeled_form(self):
    # 既存テストを更新: language は hidden、request_type を追加
    ...
    for name in ("name", "email", "request_type", "domain", "availability", "message"):
        self.assertRegex(source, rf'<(?:input|select|textarea)[^>]+name="{name}"[^>]+required')
    self.assertRegex(source, r'<input[^>]+type="hidden"[^>]+name="language"[^>]+value="francais"')
    self.assertNotIn('value="mini-feedback">Mini retour', source.split('name="domain"', 1)[1].split("</select>", 1)[0])

def test_booking_offer_query_maps_to_consistent_analytics_ids(self):
    script_source = html("assets/js/fr-site.js")
    for query_value, analytics_value in (
        ("free-consultation", "free_consultation"),
        ("free-contact", "free_consultation"),
        ("mini-feedback", "mini_feedback_29"),
        ("individual-session", "individual_session_70"),
    ):
        self.assertIn(f'"{query_value}": "{analytics_value}"', script_source)

def test_calendly_bookings_count_as_free_consultation(self):
    tracking = html("assets/js/fr-tracking.js")
    self.assertNotIn('offer: "individual_session_70",\n      cta_position: "calendly"', tracking)
    self.assertIn('"free_consultation"', tracking)
    self.assertNotIn('"free_contact"', tracking)
```

`test_booking_loads_calendly_only_after_action` と `test_booking_links_to_privacy_notice` はそのまま残す。

- [ ] **Step 3: 失敗を確認**

Run: `python3 -m pytest -q tests/test_fr_restructure.py -k booking_or_calendly 2>&1 | tail -5`
Expected: 上の4テストが FAIL

- [ ] **Step 4: `fr/booking.html` を書き換える**

- h1: `Demander un premier échange gratuit`。導入文に無料相談の事実（30 minutes, sur Zoom, une seule fois par personne, en français, partitions et sons regardés ensemble pendant l’échange — rien à envoyer à l’avance）。
- フォーム（`#contact-form`）を Calendly 欄（`#reservation`）より前に置く。フォームの直前に「Le calendrier est souvent complet. Écrivez-moi directement : je vous réponds dès que possible et nous trouvons un créneau ensemble.」の趣旨の文。
- 項目: `request_type`（select, required、`free-consultation`「Premier échange gratuit (30 min)」既定選択 / `individual-session`「Séance individuelle — 70€ / 60 min」/ `mini-feedback`「Mini retour écrit — 29€」）、`domain` から `mini-feedback` を削除、`language` は hidden `francais` ＋「Les échanges et les séances se déroulent en français.」の一文、`project_url` のヒントを「facultatif — vous pourrez aussi partager vos fichiers pendant l’échange」の趣旨に。
- Calendly 欄の見出し: `Un créneau est disponible ? Réservez directement`、説明に「Si aucun horaire ne vous convient, utilisez le formulaire ci-dessus.」。既存の `data-calendly-url`、`data-track="begin_booking"` は維持し、その要素の `data-offer` を `free_consultation` に。
- 送信ボタン: `Envoyer ma demande`（既存）。

- [ ] **Step 5: `assets/js/fr-site.js` を更新**

`analyticsOffers` を Global Constraints の表のとおりにし、`free-contact` → `free_consultation` を追加。`applyOfferFromQuery()` で `request_type` の選択も合わせる。新規 `syncOfferWithRequestType(form: HTMLFormElement): void` を同ファイルに追加し、`request_type` の `change` で隠し項目 `offer` を更新する（`mini-feedback` → `mini_feedback_29` など同じ表を使う）。

- [ ] **Step 6: `assets/js/fr-tracking.js` を更新**

Calendly の `submit_booking` の `offer` を `"free_consultation"` に。`acs:form-success` の既定値を `"free_consultation"` に。

- [ ] **Step 7: テストを実行**

Run: `python3 -m pytest -q tests/test_fr_restructure.py 2>&1 | tail -3`
Expected: Task 1 の4テストが PASS。`test_one_click_emits_one_explicit_event` も PASS。

- [ ] **Step 8: 動作確認（Playwright、file://）**

`fr/booking.html`、`fr/booking.html?offer=mini-feedback`、`fr/booking.html?offer=free-contact` を開き、隠し項目 `offer` がそれぞれ `free_consultation` / `mini_feedback_29` / `free_consultation`、選択項目も一致すること。選択を「Séance individuelle」に変えると `offer` が `individual_session_70` になること。
Expected: 3ケースと変更後の値がすべて一致

- [ ] **Step 9: 全体テストとコミット**

Run: `python3 -m pytest -q tests 2>&1 | grep FAILED | sort | comm -13 <scratchpad>/baseline_failures.txt -`
Expected: 出力なし（新しい失敗がない）

```bash
git checkout -- tests/__pycache__ ; rm -f tests/__pycache__/*pytest-*.pyc
git add fr/booking.html assets/js/fr-site.js assets/js/fr-tracking.js tests/test_fr_restructure.py
git commit -m "フランス語版: 予約ページを無料相談フォーム中心にし、申し込み種別を統一"
```

---

### Task 2: トップページを「悩み → 無料相談」の8セクションに組み直す

**Files:**
- Modify: `fr/index.html`
- Modify: `assets/css/fr-site.css`（末尾に追加のみ。既存規則は変更しない）
- Modify: `assets/js/acs-header.js`（`fr:` 設定のみ、約21–40行）
- Test: `tests/test_fr_restructure.py`, `tests/test_public_site_final.py`（`FrenchFinalTests`）, `tests/test_design_system.py`（フランス語の部分）

**Interfaces:**
- Consumes: Task 1 の `booking.html?offer=free-consultation#contact-form`、`booking.html?offer=individual-session#contact-form`、`booking.html?offer=mini-feedback#contact-form`。
- Produces: セクション id（この順）: `top`, `blocages`, `methode`, `enseignante`, `experience`, `formats`, `questions`, `contact`。Task 3 とヘッダーはこの id だけを参照する。

- [ ] **Step 1: 失敗するテストを書く（既存テストの置き換え）**

`tests/test_fr_restructure.py`:

```python
def test_homepage_leads_with_creative_blocks_and_eight_sections(self):
    source = html("fr/index.html")
    ids = ("top", "blocages", "methode", "enseignante", "experience", "formats", "questions", "contact")
    positions = [source.index(f'id="{i}"') for i in ids]
    self.assertEqual(positions, sorted(positions))
    for legacy in ("resultats", "entrypoints", "process", "format", "conditions"):
        self.assertNotIn(f'id="{legacy}"', source)
    self.assertEqual(1, len([h for h in load_page("fr/index.html").headings if h["tag"] == "h1"]))

def test_hero_offers_free_consultation_first(self):
    source = html("fr/index.html")
    hero = source.split('id="blocages"', 1)[0]
    self.assertIn("hero-collage2.png", hero)
    self.assertRegex(hero, r'href="booking\.html\?offer=free-consultation#contact-form"[^>]*data-track="click_primary_cta"[^>]*>\s*Demander un premier échange gratuit')
    self.assertRegex(hero, r'href="#methode"[^>]*data-track="click_secondary_cta"')
    self.assertIn("IRCAM", hero)

def test_instructor_section_shows_verified_credentials(self):
    section = html("fr/index.html").split('id="enseignante"', 1)[1].split('id="experience"', 1)[0]
    for fact in ("Genève", "IRCAM", "Le Fresnoy", "Klangforum Wien", "Ensemble Proton Bern"):
        self.assertIn(fact, section)
    self.assertIn("hero-atelier-documentary.webp", section)

def test_formats_list_free_consultation_first_and_keep_prices(self):
    section = html("fr/index.html").split('id="formats"', 1)[1].split('id="questions"', 1)[0]
    for price in ("19€", "29€", "70€ / 60 min"):
        self.assertIn(price, section)
    self.assertLess(section.index("Premier échange gratuit"), section.index("70€ / 60 min"))
    self.assertIn("booking.html?offer=individual-session#contact-form", section)

def test_faq_answers_full_calendar_and_has_structured_data(self):
    source = html("fr/index.html")
    faq = source.split('id="questions"', 1)[1].split('id="contact"', 1)[0]
    for phrase in ("calendrier", "Zoom", "30 minutes", "une seule fois", "français"):
        self.assertIn(phrase, faq)
    self.assertIn("FAQPage", json.dumps(structured_data(source), ensure_ascii=False))
```

既存の `test_offers_show_exact_prices_and_distinct_destinations` は `begin_booking` の期待値を `booking.html?offer=free-consultation#contact-form` に、`test_individual_session_is_project_support` の「documents peuvent être envoyés avant la séance」を「vous pourrez partager vos fichiers pendant la séance」の趣旨の文に、`test_french_header_targets_new_sections` を新アンカー（`#blocages`, `#methode`, `#enseignante`, `#formats`, `#questions`）と相談ボタン `consultation: "Premier échange gratuit"` に更新する。`test_homepage_uses_requested_positioning_and_six_sections`, `test_hero_uses_real_photo_and_requested_ctas`, `test_outcomes_describe_results_before_disciplines` は上の新テストで置き換えて削除。`test_homepage_metadata_matches_positioning` は新しい title/description に更新（title に「Cours de composition en ligne」を含める）。

`tests/test_public_site_final.py` の `test_french_home_has_two_scoped_first_contact_ctas`, `test_french_lesson_navigation_uses_current_sections`, `test_french_home_consolidates_artist_introduction`、および `tests/test_design_system.py` の旧フランス語構成（`#resultats`, `free-contact`, 旧 h1）を参照する箇所を、同じ新しい id・offer に合わせて更新する。すでに失敗している `test_french_home_uses_project_support_split_hero` と `test_french_home_uses_real_documentary_hero`（導入写真の差し替えを前提）は変更しない（失敗のまま）。

- [ ] **Step 2: 失敗を確認**

Run: `python3 -m pytest -q tests/test_fr_restructure.py tests/test_public_site_final.py tests/test_design_system.py 2>&1 | tail -5`
Expected: 新テストが FAIL

- [ ] **Step 3: `fr/index.html` を組み直す**

設計書 6-1 の表のとおり8セクションを作る。要点:
- `top`: h1 は悩みに寄り添う一文（例「Votre pièce n’avance plus ? Clarifions ensemble ce qui la retient.」）、講師の一行（Genève と IRCAM を含む）、主ボタン → `booking.html?offer=free-consultation#contact-form`（`data-track="click_primary_cta"`, `data-offer="free_consultation"`）、副ボタン → `#methode`（`click_secondary_cta`）。導入写真は現状の `hero-collage2.png` の `<img>` をそのまま移す。
- `blocages`: `fr-outcomes` の部品で6項目（形式・構成／素材の展開／音色・電子音響・Max/MSP／和声・対位法・オーケストレーション／DAW・MAO／仕上げ・作品集・応募）。旧 `resultats` の文は統合。
- `methode`: 3ステップ（フォームまたは Calendly → 無料相談30分・Zoom・1回・当日一緒に見る → 必要なら 70€ のレッスン）＋既存の考え方の文を短縮。
- `enseignante`: 現在 `experience` にある講師紹介ブロック（`hero-atelier-documentary.webp` の figure と文）を移し、経歴（東京藝術大学作曲科、ジュネーブ高等音楽院 音楽教育修士、IRCAM Cursus、スイスの音楽院での指導、Le Fresnoy / Klangforum Wien / Ensemble Proton Bern / IRCAM との協働）とオンラインで教える理由を加える。
- `experience`: 作品カード5本は変えない（`fr-works` の最後の1枚の span 規則も維持）。
- `formats`: 無料相談カードを先頭に（`data-offer-view="free_consultation"`）。70€ カードのボタン → `booking.html?offer=individual-session#contact-form`（`data-track="begin_booking"`）。29€・19€ は既存のまま。料金調整の一文を残す。
- `questions`: `<details>` で6〜8問（必須: 予約枠がない場合／無料相談の内容／レベル・ジャンル不問／作曲は初めてで演奏経験がある場合／フランス語・Zoom／国による料金調整）。`FAQPage` の JSON-LD を既存の `@graph` に追加。
- `contact`: 短い一文と主ボタン（無料相談）。予約枠が埋まっていても直接連絡でよい旨。
- title / description / og を更新（Global Constraints の文体、title に「Cours de composition en ligne」）。

- [ ] **Step 4: `assets/css/fr-site.css` に最小限の追加**

講師欄（写真と文の2カラム、1023px 以下で1カラム）、FAQ の `<details>`、`blocages` が `fr-outcomes` で足りない場合のみ。既存規則は変更しない。

- [ ] **Step 5: `assets/js/acs-header.js` の `fr:` 設定を更新**

`links`: `["Blocages","index.html#blocages"]`, `["Méthode","index.html#methode"]`, `["Enseignante","index.html#enseignante"]`, `["Formats","index.html#formats"]`, `["Questions","index.html#questions"]`。`consultation: "Premier échange gratuit"`, `consultationHref: "booking.html?offer=free-consultation#contact-form"`, `trackingOffer: "free_consultation"`。`ja:` 設定は変更しない。

- [ ] **Step 6: テストを実行**

Run: `python3 -m pytest -q tests 2>&1 | grep FAILED | sort | comm -13 <scratchpad>/baseline_failures.txt -`
Expected: 出力なし。Task 2 の新テストはすべて PASS。

- [ ] **Step 7: コミット**

```bash
git checkout -- tests/__pycache__ ; rm -f tests/__pycache__/*pytest-*.pyc
git add fr/index.html assets/css/fr-site.css assets/js/acs-header.js tests/test_fr_restructure.py tests/test_public_site_final.py tests/test_design_system.py
git commit -m "フランス語版: トップページを制作の悩みから無料相談へ導く構成に組み直し"
```

---

### Task 3: 個別ページの申し込みを無料相談に揃える

**Files:**
- Modify: `fr/composition-lesson.html`, `fr/harmony-analysis-lesson.html`, `fr/electroacoustic-lesson.html`, `fr/mao-lesson.html`
- Test: `tests/test_fr_restructure.py`（`FrenchDetailPageContractTests`）

**Interfaces:**
- Consumes: Task 1 の予約ページのアンカーと offer 値、Task 2 のトップのアンカー（`index.html#formats` など、旧 `#resultats` は使わない）。

- [ ] **Step 1: 失敗するテストを書く**

```python
def test_detail_pages_lead_to_free_consultation(self):
    for page_path in ("fr/composition-lesson.html", "fr/harmony-analysis-lesson.html",
                      "fr/electroacoustic-lesson.html", "fr/mao-lesson.html"):
        source = html(page_path)
        self.assertIn("booking.html?offer=free-consultation#contact-form", source, page_path)
        self.assertIn("calendrier", source, page_path)
        self.assertNotIn("offer=free-contact", source, page_path)
        self.assertNotIn("#reservation", source, page_path)
        self.assertIn("70€", source, page_path)
```

`test_detail_prices_remain_70_euros_for_60_minutes` はそのまま残す。

- [ ] **Step 2: 失敗を確認**

Run: `python3 -m pytest -q tests/test_fr_restructure.py -k detail_pages_lead 2>&1 | tail -3`
Expected: FAIL

- [ ] **Step 3: 4ページを更新**

主ボタンを `booking.html?offer=free-consultation#contact-form`（`data-track="click_primary_cta"`, `data-offer="free_consultation"`、文言「Demander un premier échange gratuit」）に。70€ のレッスンへの案内は `booking.html?offer=individual-session#contact-form`。申し込み付近に「Le calendrier est souvent complet : écrivez-moi directement, nous trouverons un créneau.」の趣旨の一文。本文の専門的な内容は変えない。

- [ ] **Step 4: テストとコミット**

Run: `python3 -m pytest -q tests 2>&1 | grep FAILED | sort | comm -13 <scratchpad>/baseline_failures.txt -`
Expected: 出力なし

```bash
git checkout -- tests/__pycache__ ; rm -f tests/__pycache__/*pytest-*.pyc
git add fr/*-lesson.html tests/test_fr_restructure.py
git commit -m "フランス語版: 個別ページの申し込みを無料相談に統一"
```

---

### Task 4: 表示とリンクの最終確認

**Files:**
- 変更なし（不具合があれば該当タスクのファイルを直して再コミット）

- [ ] **Step 1: 全フランス語ページを 390px と 1440px で撮影（Playwright、file://、deviceScaleFactor 1）**

対象: `fr/index.html`, `fr/booking.html`, 個別4ページ。各ページで `document.documentElement.scrollWidth <= window.innerWidth` を確認。
Expected: 全ページ・両幅で横スクロールなし。トップの主ボタンが最初の画面に見える。

- [ ] **Step 2: リンクとアンカー**

Run: `python3 -m pytest -q tests/test_fr_restructure.py -k "links_and_fragments or sitemap or header" 2>&1 | tail -3`
Expected: PASS

- [ ] **Step 3: 最終の全体テスト**

Run: `python3 -m pytest -q tests 2>&1 | tail -1` と `comm -13` による新規失敗チェック
Expected: 失敗は29件以下、新しい失敗なし。

- [ ] **Step 4: 日本語ページが変わっていないことを確認**

Run: `git diff --stat main -- ja/`
Expected: 出力なし
