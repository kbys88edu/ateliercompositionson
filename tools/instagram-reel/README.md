# Instagram リール — Advanced 生徒募集（作業の引き継ぎ）

公開サイトとは関係のない制作用ツールです（`main` には入れない）。

## 現在の状態（第10稿）
- 1080×1920・30fps・24.4秒。スイスポスター風（Inter Display Black の大きな英単語、白黒写真＋粒子、罫線、黒い四角）。
- 小さい文字はすべて削除済み。各要素は「一瞬で現れる」だけ（ズーム・フェード・スライドなし）。場面はハードカット。
- 写真はサイト内の実写のみ（AI 生成・ストック不可）。
- 効果音：要素が現れるフレームに同期（38か所、検出は自動）。線＝カチ、単語＝カチャ（好評）、顔パネル＝小さなガラス玉、写真・場面転換＝ガラスのタップ。**音程はすべて背景の和音の構成音**（実測で±2.6セント以内）。
- **背景（第10稿）：Studio Cucurbits の VST3（Violin・Flute・Clarinet・Cello）で鳴らした録音に差し替え。** すべて ppp（velocity 22）、楽器内のルームはオフ（リバーブは共通のホール）。ヴァイオリン＝ハーモニクス・駒寄り・軽い弓、フルート＝エアー＋薄いフラッターの2層、クラリネット＝息（Air。バスは音域外なので1オクターブ上）、チェロ＝スル・ポンティチェロのトレモロ。和音の各声部は別インスタンスで鳴らす。背景の平均 -28.7dBFS、ピーク -1dBFS は第9稿と同じ。
  - 注：ヴァイオリンの自然ハーモニクスは純正律の倍音なので、長3度系の音が平均律より約 -12セント低い（実際のハーモニクスと同じ性質）。
- 合成背景（第9稿まで、`--stems` なしで今も使える）：9th/11th の浮遊和音（D Lydian 9(#11) → Bm11 → Gmaj9(#11) → Em11 → Cmaj9(#11) → D 9(#11,13)、場面ごとに0.6秒でクロスフェード）。フルートのエアーフラッター、ヴァイオリンのハーモニクス、クラリネットの息、弦のトレモロを帯域ノイズから合成し、約3.5秒のホールリバーブ。背景は効果音よりずっと小さく、200Hz以下はカット。

## ファイル
| ファイル | 役割 |
|---|---|
| `render.py` | 映像（無音の mp4）を描画。`python3 render.py out.mp4`、静止画は `python3 render.py still.png 3.3` |
| `sfx.py` | 要素の出現フレームを検出し、和音に合わせた効果音 wav を作る。`python3 sfx.py sfx.wav` |
| `ambient.py` | 背景＋リバーブを作り、効果音とミックス。`python3 ambient.py sfx.wav mix.wav --stems out/bed`（`--stems` なしなら合成背景） |
| `cucurbits_bed.py` | MIDI を Cucurbits の VST3 で鳴らし、楽器ごとの wav を書き出す。`python3 cucurbits_bed.py VST3_DIR midi/ out/bed`（`pip install pedalboard mido`） |
| `export_midi.py` | 背景の和音を楽器ごとの MIDI（60BPM＝1拍1秒）に書き出す。`python3 export_midi.py midi/` |

手順（第10稿）：
```bash
python3 export_midi.py midi/
python3 cucurbits_bed.py VST3_DIR midi/ out/bed
python3 render.py out/reel.mp4
python3 sfx.py out/sfx.wav
python3 ambient.py out/sfx.wav out/mix.wav --stems out/bed
```
`VST3_DIR` には `Violin.vst3` `Flute.vst3` `Clarinet.vst3` `Cello.vst3` を置く（シンボリックリンク可）。クラウドでも SC-Plugins を開発用ビルド（`-DSC_DEVELOPMENT_LICENCE_BYPASS=ON`、カタログは `scripts/catalogue/current.py acquire`）で作れた。

最終的な結合：
```bash
ffmpeg -i reel.mp4 -i mix.wav -map 0:v -map 1:a -c:v copy -c:a aac -b:a 256k -shortest -movflags +faststart reel_final.mp4
```
必要なもの：Python 3（numpy, Pillow）、ffmpeg、フォント Inter Display と IPA Pゴシック（パスは環境変数 `ACS_INTER_DIR`, `ACS_JP_FONT`、画像は `ACS_IMAGES` で変更可）。

## 次にやること（ローカルで）
1. ~~Studio Cucurbits の VST で背景を差し替える~~（第10稿で完了）。
2. **Babel の作業映像を入れる。** Google Drive の `Babel_Archive` と `20261122_IRCAM Forum Tokyo_BABEL_01–04.mov`。2・3・5番目の場面（listen / write-and-rewrite / sound）の写真と差し替え候補。
3. 投稿文（キャプション）に料金と「プロフィールのリンクから無料相談へ」を書く（動画内の小さい字は削除したため）。

## 守ること
- 動きは「現れる」だけ。ズーム・フェード・スライドは入れない。
- 小さい文字は入れない。
- AI 生成画像・ストック写真は使わない。
- 効果音の音程は背景の和音の構成音に合わせる。サイン波そのままの「ポン」は不可（ガラスの質感）。
