# 見た目を保って、四角形のままポリゴンを減らす

`sop_graph_job` の `quad_reduce` は、出来上がったモデルの面を減らします。結果は四角形のままで、輪郭、UV、材質の境目、折れ目、陰影（法線）、点の属性（ウェイト、保存したシェイプ）を保ちます。

## 使い方

```json
{"id": "light", "type": "quad_reduce", "params": {}}
```

入力0に、UVと法線の付いたモデル（2万点まで）をつなぎます。何も書かなければ、元の形からのずれが、モデルの一番長い辺の0.3%以内に収まる範囲で、いちばん少ない面数を自動で探します。

| `params` | 意味 | 既定 |
|---|---|---|
| `goal` | `look`：見た目が保てる最小の面数を探す。`count`：およその面数を指定する | `look` |
| `max_deviation` | 許すずれ（一番長い辺に対する%）。近くで見るものは 0.1、遠くで見るものは 0.5〜1 | 0.3 |
| `max_uv_shift` | 絵が面の上で滑ってよい量（テクスチャの幅に対する%） | 1 |
| `count` | `goal: "count"` のときの面数。ちょうどの数では三角形が要るときは、少し多めになります | 1000 |
| `crease_angle` | これより鋭い折れ目を保つ（度）。180なら保たない | 40 |
| `detail_group`・`detail_weight` | 面を多めに残す点グループ（顔、手、曲がる関節）と、その強さ。大きくしすぎると、グループの外の形が崩れます。`goal: "count"` では 1〜2 が目安です | なし・2 |
| `join_triangles` | 三角形だけのモデルを、先に四角形へ組み直す | 1 |
| `weld` | 開いた辺で同じ場所にある点を、先に1つにする（GLB の UV の切れ目に隙間が開くのを防ぐ） | 1 |
| `keep_normals` | 元の面の法線を写し、陰影を保つ。0なら法線を消すので、後ろに `normal` をつなぐ | 1 |

そのまま使える要求は、`sop_graph_examples` の `quad_light` です。

- **ゲーム用の GLB など、三角形だけのモデル**：骨付きの `.glb`・`.fbx` は、まず `assembly_job` に入れます（`skin: true`）。その応答の `parts[].copy.converted.sha256` と部品の id を `job_output` の `sha256`・`part` に書くと、ウェイトごと読めます。減らしたら、その出力を同じ骨格の `assembly_job` に戻します。骨のない`.obj`・`.fbx`・`.bgeo` は `file_import` で読めます。UVの切れ目、材質の境目、鋭い折れ目をまたいで四角形にはしません。
- **減らして消える起伏**：元の形を `bake` の `high`、減らした形を `low` にして、ノーマルマップへ移します（[SCULPTING.md](SCULPTING.md)）。`max_deviation` を大きくして面をもっと減らすときに合います。
- **段階的なLOD**：`quad_reduce` を、`max_deviation` を変えて何個かつなぎます。ずれは、それぞれの入力に対して測ります。
- 左右対称のモデルでも、結果の面の並びは左右で同じになるとは限りません。

## 応答（`quad_reduces`）

- `faces_before`・`faces`・`kept_percent`、減らす前後の四角形・三角形の数（`before`・`after`、`quad_share` は四角形の割合）、四角形に組み直した三角形の数（`joined_triangles`）。
- `deviation`：元の形とのずれ。減らした形の点と面の中心から元の面までと、元の点から減らした形までの両方向で、全部の点を測ります。`max`・`mean` は m、`max_percent` は一番長い辺に対する%です。
- `weights`（骨付きのときだけ）：点ごとのウェイトの合計（`sum_min`・`sum_max`）と、元との差（`p95_change`・`max_change`）。ウェイトは、元の面の同じ場所から骨ごとに読み直します。`goal: "look"` では、95%の点で差が0.05以内に収まる面数を選びます。
- `uv_shift`：同じ場所の絵がどれだけ滑ったか（テクスチャの幅が1）。判定に使うのは `p95`（95%の面が収まる値）です。`max` は、UVの切れ目のそばの面が1枚でも切れ目の反対側と比べられると、大きく出ることがあります。`max` だけが大きいときは、切れ目のあたりを画像で確かめてください。`border_mismatch`：材質・名前・グループが下の面と違う面の割合。`open_edges`：開いた辺の数。
- `warnings`：
  - `hardly_reduced`：許したずれの中では、ほとんど減らせませんでした。`try_deviation` に、1割以上減らせる `max_deviation` が入ります。
  - `not_all_quads`：三角形などが残りました。もとの形にあった三角形（球の極など）は残ることがあります。
  - `over_max_deviation`・`far_from_count`（`goal: "count"`）、`uv_moved`、`border_moved`、`flipped_faces`、`opened`（閉じた形に隙間ができた）、`weights_changed`、`weights_do_not_sum_to_1`、`lost_attributes`。

## 仕組み

中身は Houdini 標準の PolyReduce 2.0（四角形を保つモード）と、固定の VEX です。ワーカーは面数を変えながら実際に減らして測り、条件に合う最小の数を選びます。保存した HIP では、ノードの中の `reduce` の `Number To Keep` を手で変えられます。
