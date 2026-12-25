# 形を彫り、細部を画像に焼き込む

ブラシでの盛り上げや溝彫り、マスク、左右対称、ボクセルでの足し引き、均一メッシュへの作り直し、しわ・毛穴・布目、自動UV、ノーマル・AOなどの焼き込みを `sop_graph_job` の中で行います。手で描く代わりに、位置・半径・強さ・通り道を数値で指定します。

## 基本の流れ

1. **大まかな形を作ります。** 球や箱などを `voxel_build`（足す・くり抜く・交差、`blend` で溶け合わせる）でまとめるか、`merge` してから `voxel_remesh` で均一なメッシュにします。
2. **`sculpt` で彫ります。** 大きい形から小さい形の順に、1つのノードへ最大40筆を書きます。
3. **面が伸びた所は `voxel_remesh` で作り直し**、続きを次の `sculpt` で彫ります。
4. **細部は `sculpt_detail` を重ねます。** メッシュより細かい模様は、次の `bake` で画像にします。
5. **軽いメッシュを作ります。** 同じ形から `polyreduce`（四角形のまま減らすなら [`quad_reduce`](QUAD_REDUCE.md)）→ `uv_auto` → `normal` とつなぎ、これを出力にします。
6. **`bake` で焼き込みます。** `high` に `sculpt_detail` の枝の最後を書きます。この枝だけは出力につながっていなくてかまいません。

彫った変化を保存して強さを変えたり、シェイプキーにしたり、どこが変わったかを色で見たりする方法は [SHAPE_KEYS.md](SHAPE_KEYS.md) にあります。

そのまま使える要求は、`sop_graph_examples` の `sculpt_form`（形を彫る）と `bake_detail`（焼き込みと材質）です。

## ブラシ（`sculpt` の `strokes`）

| `brush` | 動き | `strength` |
|---|---|---|
| `raise` / `dig` | 通り道の面の向きに盛る / へこませる | m |
| `inflate` | それぞれの点の法線の向きに膨らませる | m |
| `groove` | 細い溝を彫る（`falloff: "sharp"` が合います） | m |
| `smooth` | ならす（`iterations` は回数） | 0〜1 |
| `pinch` | 通り道に寄せる | 0〜1 |
| `mask` / `unmask` | 効かせる範囲を塗る / 消す | 0〜1 |

- `path` は1〜32点の `[x, y, z]` です。滑らかな曲線でつなぎます。1点なら1回押すだけです。`snap: 1`（既定）は通り道を面の上に載せるので、点は面の近くにあれば足ります。
- `radius` は、メッシュの辺の長さの3倍以上にします。小さいと `strokes[n]_finer_than_the_mesh` と警告します。
- `taper` は両端で弱める割合、`through: 1` は裏側の面にも効かせる指定です。
- 左右対称の面をまたぐ線（口など）は、通り道を少し反対側から始めると、真ん中が途切れません。
- `mask: "inside"` は塗った所だけ、`"outside"` は塗っていない所だけに効きます。`mask_group` に点グループのノードを書くと、最初からその範囲が塗られます。マスクは次の `sculpt` と `sculpt_detail` にも引き継ぎます。
- `symmetry: "x"` は、すべての筆を反対側にも行います。すでに片側だけ変えた形は、`sculpt_mirror`（入力0に変えた後、入力1に変える前）で反対側に写します。

## ボクセル（`voxel_build`・`voxel_remesh`）

重なりや小さな穴を気にせずに形をまとめます。`voxel_size` が新しいメッシュの辺の長さです。`grow` は太らせる量で、負の値なら削ります。`smooth` は全体をならす回数です。`voxel_size` の2倍より薄い部分は消えます。UVとグループは残りません。

## 焼き込み（`bake`）

`artifacts/bake/<種類>.png` に8bitの画像を書きます。

| 種類 | 値の意味 |
|---|---|
| `normal` | 接空間のノーマルマップ。緑は+V（`flip_green: 1` でDirectX向け） |
| `ao` | 白が開けた所、黒がふさがった所 |
| `height` | 0.5が軽いメッシュの面、白が `height_range`（m）だけ外側 |
| `curvature` | 0.5が平ら、明るいのが角、暗いのがくぼみ |
| `color`・`roughness`・`metallic` | 角の擦れとくぼみの汚れを形から作った画像（`wear` で調整）。`color` だけsRGB |

`materials` では `bake_<種類>` の名前で使います（例：`"normal_texture": "bake_normal"`）。`base_color`・`roughness`・`metallic` の数値は画像に掛かりますが、ベイク画像を使うときに省略すると1になり、画像の値がそのまま出ます。`sculpt_detail` は画素ごとに計算するので、2万点の上限より細かい模様も画像に出ます。模様の幅は `texel_size` の4倍以上にしてください。

## 結果の読み方

まず `sculpts[].warnings` と `bake.warnings` を見ます。

- `strokes[n]_touched_nothing`：通り道が形から離れているか、マスクで隠れています。
- `strokes[n]_finer_than_the_mesh`：半径に対してメッシュが粗すぎます。
- `folded_faces`：強さが大きすぎて面が裏返りました。弱い筆に分けるか、作り直しをはさみます。
- `texels_missed_the_high_mesh`：2つの形が離れています。`max_distance` を上げます。
- `uv_overlap`：軽いメッシュのUVが重なっています。`uv_auto` の `merge_threshold` を下げると、島が細かく分かれて重なりがなくなります。
- `low_has_no_normals`：`uv_auto` の後に `normal` を入れます。

## できないこと

手で描く操作、流れのきれいな四角形への自動リトポロジー、2万点を超えるメッシュの彫り込みはできません。高密度の細部は画像として焼き込みます。
