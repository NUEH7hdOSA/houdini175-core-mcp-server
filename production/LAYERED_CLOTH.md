# 重ね着と細かい布の作り方

`sim_cloth` で布を掛け、`sim_solver` で伸びを戻して、下の層にめり込まない形に仕上げるまでの手順と注意点です。項目ごとの範囲と既定値は [README.md](README.md) の「布・ソフトボディ・粒・Solver SOP・剛体」にあります。

## 基本の流れ

1. **内側から1層ずつ作ります。** 1つのジョブで1層です。次の層では、体と、仕上がった内側の服（`job_output` で読み込む）を `merge` して「下の層」にします。下の層は5000点まで、面は外向きにします。
2. **留める点を選びます。** `group_box` などで点を選び、`pin_group` に書きます。`sop_graph_estimate` の `simulations[].group_points` で、Houdini を起動せずに点数を確かめられます（数えられないときは理由が返ります）。
3. **`sim_cloth` で掛けます。** 入力0に布、入力1に下の層をつなぎます。布が4000点を超えるときや時間がかかるときは、`proxy_points` で軽い布にして解きます。
4. **`sim_solver` で仕上げます。** 入力0に掛けた布、入力1に下の層、入力2に掛ける前の布（休止形。入力0と点と面が同じ形）をつなぎ、`stretch_iterations` を1以上にします。
5. **結果を読みます。** `simulations[].cloth` の `warnings` から見ます。

## そのまま使える要求

`sop_graph_examples` に `{"name": "cloth_layer"}` を送ると返る、作例の要求です。筒の服（1536点）を800点の軽い布で解き、上端をやわらかく留めて、体の上で仕上げます。`sop_graph_estimate` で確かめてから `sop_graph_job` に送ります。

```json
{
  "delivery": "hip_bgeo_glb",
  "nodes": [
    {"id": "skirt", "type": "tube", "params": {"radius": [0.24, 0.3], "height": 0.6, "center": [0, 0.85, 0], "rows": 32, "cols": 48, "caps": 0}},
    {"id": "fine", "type": "triangulate", "params": {}},
    {"id": "waist", "type": "group_box", "params": {"element": "point", "center": [0, 1.15, 0], "size": [0.8, 0.02, 0.8]}},
    {"id": "body", "type": "tube", "params": {"radius": [0.2, 0.26], "height": 1.2, "center": [0, 0.6, 0], "rows": 12, "cols": 40, "caps": 1}},
    {"id": "drape", "type": "sim_cloth", "params": {"frame": 48, "ground": 0, "self_collisions": 0, "thickness": 0.005, "pin_group": "waist", "pin_falloff": 0.08, "proxy_points": 800}},
    {"id": "settle", "type": "sim_solver", "params": {"frame": 6, "pin_group": "waist", "pin_falloff": 0.08, "collide_gap": 0.004, "stretch_iterations": 10}}
  ],
  "connections": [
    {"src": "skirt", "dst": "fine", "input": 0},
    {"src": "fine", "dst": "waist", "input": 0},
    {"src": "waist", "dst": "drape", "input": 0},
    {"src": "drape", "dst": "settle", "input": 0},
    {"src": "body", "dst": "drape", "input": 1},
    {"src": "body", "dst": "settle", "input": 1},
    {"src": "waist", "dst": "settle", "input": 2}
  ],
  "output": "settle"
}
```

## 値の選び方

| したいこと | 項目 | 目安 |
|---|---|---|
| 細かい布を速く解く | `sim_cloth` の `proxy_points` | 50〜4000。元の布は20000点まで。少ないほど速く、折り目は粗くなります |
| 留めた所の境目をなだらかにする | `pin_group` と `pin_falloff` | `pin_falloff` は、強さが1から0へ下がる距離（m）。作例は 0.08 |
| 点ごとに留める強さを決める | `pin_strength` | 0〜1 の点属性の名前。1 は動かず、0 は自由 |
| 体に貼る | `attach_group` | 入力1の衝突物が要ります |
| 離れた端を縫い寄せる | `stitch_group`・`stitch_target`・`stitch_rest_scale` | 0 で閉じ、1 で始めのすき間を保ちます |
| 伸びを戻す | `sim_solver` の `stretch_iterations` | 作例は 10。点の数 × `frame` × 回数は1500000まで |
| 下の層とのすき間 | `sim_solver` の `collide_gap` | m。作例は 0.004 |

- `pin_group`・`pin_strength`・`pin_falloff` を使う `sim_cloth` には、`self_collisions: 0` が要ります。
- `proxy_points` は `subdivide`・`smooth`・`thicken` と一緒に使えません。厚み付けなどは後ろのノードで行います。

## 結果の読み方

| 見る所 | よい状態 | そうでないとき |
|---|---|---|
| `warnings` | 空 | 下の行で原因を探します |
| `motion.settled` | true | `frame` を増やすか、`sim_solver` で仕上げます |
| `contacts.crossings`・`points_inside` | 0 | 下の層の面が外向きかを確かめ、`collide_gap` か `thickness` を大きくします |
| `edges.over_5_percent`・`max_stretch` | 0 に近い | `sim_solver` で伸びを戻すか、`proxy_points` を増やします |
| `pins.fixed`・`fixed_max_move` | 留めたい点数・0 | `group_box` の範囲を見直します |

`over_5_percent` は百分率ではなく 0〜1 の割合です（0.0085 は 0.85 %）。

## 注意点

### 軽い布で解くと、折り目の近くで辺の長さが変わります

元の細かい点は、軽い布の三角形に乗って動きます。軽い布の折り目をまたぐ細かい辺は、長さが実際の布より大きく変わることがあります。`max_stretch` と `max_shrink` は一番変わった1本の値なので、`over_5_percent` と合わせて判断します。

Houdini Core 17.5.460 で測った値です。

| 試験 | 5%を超えて変わった辺 | 最大の伸び | 最大の縮み |
|---|---|---|---|
| 7200点の2枚の布を1000点で解き、球の上へ落とす（動いている途中） | 2.3 % | 25 % | 52 % |
| 3600点の布を1500点で解き、球に掛ける | 0.85 % | 10 % | 7.7 % |
| 上の布を `sim_solver`（`stretch_iterations: 10`、5フレーム）で仕上げる | 0 % | 2.5 % | 0.25 % |

対処：後ろに `sim_solver` をつなぎ、入力2に掛ける前の布を入れます。足りなければ `proxy_points` を増やします。

### 離れた布を縫い寄せたとき、残ったすき間は結果に出ません

`seams` が調べるのは、始めに `seam_distance`（既定 0.0005 m）以内にあった点の組だけです。離して置いたパネルを `stitch_group` で縫うと、`seams.pairs` はその組を数えず、`seam_opened` の警告も出ません。`pairs: 0` は「閉じた」という意味ではありません。

縫い目は、最後のフレームまでに閉じきらないこともあります。4 cm 離した2枚を、全体を弱く留めたまま（`pin_strength` 0.05）、`stitch_rest_scale: 0.1`（目標 4 mm）で40フレーム縫った試験では、固定した端を除く39組のすき間が 1〜44 mm でした（この時点で布はまだ動いていました）。

対処：保存した HIP か BGEO を開いて、縫い目の点の距離を確かめます。閉じていなければ、`frame` を増やす、縫う端の近くの留めを弱める、始めの距離を縮めるなどを試します。最後に `fuse` で点をまとめるときは、残ったすき間より大きい `distance` が要ります。

### そのほか

- `settled` が false の形は、まだ動いている途中の形です。
- 内側か外側かは、下の層の面の向きで決まります。面が裏返っていると、正しく避けられません。
- 部分が複数ある布では、`proxy_points` の点は全体で分け合います。小さな部分が消えるときはジョブが止まるので、値を増やします。
