# 素材を重ねて質感を作る

`sop_graph_job` の `surface` ブロックは、素材の層を下から順に積み、色・ノーマル・粗さ・金属感・AO・高さの画像（PBR一式）を作ります。擦れ、さび、汚れ、苔などは、マスクで「どこに出すか」を決めます。中身は Houdini の COP2 ネットワークで、保存した HIP の `/img/job_textures` に残るので、あとから手で直せます。

そのまま使える要求は、`sop_graph_examples` の `layered_surface`（鋼・さび・塗装・ほこり）と `worn_prop`（ベイクした角の擦れ）です。

## 基本の形

```json
{"surface": {"resolution": 512, "apply": 1, "layers": [
  {"material": "steel"},
  {"material": "rust", "mask": {"where": "noise", "amount": 0.55}},
  {"material": "paint", "color": [0.5, 0.05, 0.03], "thickness": 0.1, "mask": {"where": "noise", "amount": 0.72, "softness": 0.03}},
  {"material": "dust", "mask": {"where": "hollows"}}]}}
```

- 層は1〜6枚で、最初の層が全面を覆います。
- 画像は `artifacts/cop/<種類>.png` に書きます。`outputs` の既定は `base_color`・`normal`・`orm`（赤=AO、緑=粗さ、青=金属感）で、`roughness`・`metallic`・`ao`・`height` も選べます。`base_color` だけ sRGB、ほかはリニアです。
- `apply: 1` は、画像を使った材質 `surface` も作って出力に割り当てます。出力に UV が必要です（`uv_auto` など）。
- ベイク画像も取り込んだ画像も使わなければ、上下左右に継ぎ目なく並べられます。
- `textures` ブロックとは一緒に使えません。

## 素材

`steel`（きれいな鋼）、`brushed_metal`（ヘアライン仕上げの金属）、`iron`（黒っぽい鋳鉄）、`gold`（金）、`copper`（銅）、`rust`（赤さび）、`verdigris`（緑青）、`paint`＝塗装（`color` で色を決める）、`plastic`（プラスチック）、`rubber`（ゴム）、`concrete`（コンクリート）、`plaster`（しっくい）、`stone`（ごつごつした岩）、`cobblestone`（石畳）、`marble`（磨いた大理石）、`brick`（レンガ）、`tiles`（タイル）、`wood`（木目）、`planks`（板張り）、`fabric`（平織りの布）、`denim`（デニム）、`leather`（革）、`soil`（土）、`sand`（砂）、`snow`（雪）、`moss`（苔）、`dust`（ほこり）、`dirt`（黒い汚れ）

どの素材も、書いた項目だけを変えられます。

| 項目 | 意味 |
|---|---|
| `color` / `color2` | 模様の低い所 / 高い所の色（リニア） |
| `roughness` | `[低い所, 高い所]` の粗さ |
| `metallic` | 金属感 |
| `relief` | 模様の凹凸の大きさ |
| `thickness` | 層全体を持ち上げる量（負なら削れて見える） |
| `level` | 1で下の凹凸を隠す（雪、泥）。0で下の凹凸に沿う（塗装、ほこり） |
| `scale` | 模様の細かさ（2で2倍細かい） |
| `opacity`・`seed` | 濃さ、模様の出方 |
| `pattern`・`detail` | 模様そのものを取り替える、細かい模様を足す |

全体では、`height_scale`（凹凸の深さ。細かい物は0.005、深い物は0.05くらい）、`ao_strength`、`flip_green`（1で DirectX 向き）、`seed` を変えられます。

## マスク（`mask.where`）

| 値 | 出る所 |
|---|---|
| `all` | 全面（`opacity` で薄める） |
| `noise` | まだらな斑点。`cells` で大きさ、`amount` で広さ |
| `edges` | 出っ張った角（擦れ） |
| `hollows` | くぼみ（汚れ、さび） |
| `high` / `low` | 下の層の凹凸の高い所 / 低い所（石の間の苔や雪） |
| `pattern` | 模様をマスクにする（傷 `scratches`、目地 `bricks` など） |
| `image` | 読み込んだ画像をマスクにする |

`amount` は広さ、`softness` は境目のぼかし、`breakup` はノイズで崩す量です。角やくぼみに何も出ないときは、`gain` を上げます（ベイクを使うときの既定は5）。角の丸みが大きいモデルでは、`bake.edge_width` を丸みの半径くらいにします。

## モデルの形に合わせた擦れと汚れ

ベイクを使わないとき、`edges` と `hollows` は下の層の凹凸から求めます。モデル自身の角やくぼみに合わせるには、`bake` ブロックの `curvature`・`ao`・`normal` を渡します。`normal` と `ao` は、層の凹凸と合成されます。

- **同じジョブで行う**：`bake` を書いて `surface.bake` を1にします。解像度は同じにします。
- **ベイクを使い回す**：前のジョブの返答の `bake.files` にある sha256 を使い、`"bake": {"job": "...", "curvature": "...", "ao": "...", "normal": "..."}` と書きます。層だけを何度も試せます。

## 自分で組む（`textures` ブロック）

層では足りないときは、COP2 のノードを直接つなぎます。長さはどれも画像の幅に対する割合なので、解像度を変えても見た目は変わりません。

| ノード | 働き |
|---|---|
| `cop_tile_noise` | 継ぎ目のないノイズ。`style` は smooth・ridged（ひび、葉脈）・billow・bands（木目）・veins（大理石の筋） |
| `cop_cells` | 細胞模様（`stones` で丸い石、`border` でひびやうろこ） |
| `cop_bricks` | レンガ、タイル、板 |
| `cop_weave` | 平織り、綾織り、かご編み |
| `cop_scratches` | 細い傷 |
| `cop_scatter` | 円・丸い粒・四角・六角・しずくをばらまく（リベット、小石、毛穴） |
| `cop_gradient_map` | 白黒に2〜8色を割り当てる |
| `cop_scan` | 白黒をマスクにする（広さと境目） |
| `cop_warp` | 別の画像でゆがませる。`samples` を増やすと傾きに沿ったぼかしになり、`min`・`max` で縁が欠ける |
| `cop_mask_mix` | マスクで重ねる（通常、乗算、スクリーン、オーバーレイなど9種） |
| `cop_height_mix` | 高いほうを見せる混ぜ方 |
| `cop_normal_mix` | ノーマルマップどうしを正しく重ねる |
| `cop_height_ao`・`cop_height_curvature` | 高さから AO・曲率を作る |
| `cop_wear_mask` | 曲率・AO・高さから擦れや汚れのマスクを作る |
| `cop_make_tile` | 写真などを継ぎ目なくする |
| `cop_image` | 画像を入力にする（このジョブのベイク、前のジョブの PNG、取り込みフォルダーの画像） |

## できないこと

- 手で塗ること。位置を決めて塗りたいときは、画像を取り込みフォルダーに置いて `mask.image` に指定します。
- UV の切れ目をまたいで模様をつなぐこと。模様は UV の上で作るので、切れ目では途切れます。
- Substance の `.sbsar` を読むこと。
- 1024 より大きい画像と、16bit の画像の書き出し。
