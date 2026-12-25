# 閉じた柔らかい形の一部を固定し、部品を追従させる

クッションや袋のような閉じた形の一部を留めて吊る・押し付けるときは `sim_softbody`、その動きに細かい部品（ベルト、金具など）を付いて行かせるときは `shape_follow` を使います。項目ごとの範囲と既定値は [README.md](README.md) にあります。

## 基本の流れ

1. **軽い閉じた形を用意します。** 面は外向き、4000点までです。細かい見た目の部品は含めません。
2. **留める点を `group_box` などで選び、`sim_softbody` の `pin_group` に書きます。** `self_collisions: 0` が要ります。吊るときは `ground: 0` にします。
3. **中身を選びます。** 詰まった物は `interior: "struts"`（支柱）、空気で膨らんだ物は `"pressure"` です。
4. **結果の `simulations[].body` を読みます。** まず `warnings` です。
5. **部品を `shape_follow` で追従させます。** 入力0に部品、入力1に動く前の軽い形、入力2に動いた後の軽い形をつなぎます。入力1と2は、点と面が同じ順の同じ形にします。硬い部品は `rigid_group`、動かしたくない端は `pin_group` に書きます。

## そのまま使える要求

`sop_graph_examples` に `{"name": "body_hang"}` を送ると返る作例です。上を留めて吊ったかたまりに、金具付きのベルトを追従させます。

```json
{
  "delivery": "hip_bgeo_glb",
  "nodes": [
    {"id": "bag", "type": "sphere", "params": {"radius": 0.4, "center": [0, 2, 0], "rows": 20, "cols": 24}},
    {"id": "top", "type": "group_box", "params": {"element": "point", "center": [0, 2.4, 0], "size": [1, 0.16, 1]}},
    {"id": "hang", "type": "sim_softbody", "params": {"frame": 48, "ground": 0, "self_collisions": 0, "thickness": 0.005, "interior": "struts", "strut_stiffness": 300, "pin_group": "top"}},
    {"id": "strap", "type": "box", "params": {"size": [0.08, 0.7, 0.01], "center": [0, 2, 0.42]}},
    {"id": "fine", "type": "remesh", "params": {"target_edge": 0.03, "max_points": 2000}},
    {"id": "buckle", "type": "box", "params": {"size": [0.12, 0.08, 0.03], "center": [0, 1.9, 0.42]}},
    {"id": "parts", "type": "merge", "params": {}},
    {"id": "hard", "type": "group_box", "params": {"element": "point", "center": [0, 1.9, 0.42], "size": [0.14, 0.1, 0.1]}},
    {"id": "upper", "type": "group_box", "params": {"element": "point", "center": [0, 2.35, 0.42], "size": [0.14, 0.04, 0.1]}},
    {"id": "follow", "type": "shape_follow", "params": {"rigid_group": "hard", "rigid_pieces": "whole", "rigid_falloff": 0.08, "pin_group": "upper", "pin_falloff": 0.05, "joint_distance": 0.04}},
    {"id": "all", "type": "merge", "params": {}},
    {"id": "shade", "type": "normal", "params": {}}
  ],
  "connections": [
    {"src": "bag", "dst": "top", "input": 0},
    {"src": "top", "dst": "hang", "input": 0},
    {"src": "strap", "dst": "fine", "input": 0},
    {"src": "fine", "dst": "parts", "input": 0},
    {"src": "buckle", "dst": "parts", "input": 1},
    {"src": "parts", "dst": "hard", "input": 0},
    {"src": "hard", "dst": "upper", "input": 0},
    {"src": "upper", "dst": "follow", "input": 0},
    {"src": "bag", "dst": "follow", "input": 1},
    {"src": "hang", "dst": "follow", "input": 2},
    {"src": "hang", "dst": "all", "input": 0},
    {"src": "follow", "dst": "all", "input": 1},
    {"src": "all", "dst": "shade", "input": 0}
  ],
  "output": "shade"
}
```

## `sim_softbody` の結果（`body`）

| 見る所 | 意味 | よい状態 |
|---|---|---|
| `pins.fixed`・`fixed_max_move` | 固定した点の数と、その最大の移動（m） | 留めたい点数・0 |
| `struts` | 支柱の本数（`pressure` では null） | 1以上 |
| `volume.ratio` | 終わりの体積 ÷ 始めの体積。面の向き付きで測るので、裏返ると負になります。`smallest_part_ratio` は一番減った部分の値です。形が閉じていないときは `volume` が null です | 1に近い |
| `faces.folded_edges` | 始めは90度以内だった隣どうしの面が、120度を超えて折れ重なった辺の数 | 0 |
| `faces.turned` | 部分全体の回転を除いても、始めと逆を向いた面の数。大きく垂れた形では、正常でも増えます | 0 か少数 |
| `self_intersections` | 点を共有しない面を突き抜けた辺の数（始め `start`、終わり `end`）と、突き抜けられた面の数 `faces` | `end` が `start` 以下 |
| `motion` | 最後のフレームの速度。固定点は数えません（`free_points` が数えた点数） | `settled: true` |
| `contacts` | 衝突物に触れた点、内側の点、交差した辺、最小のすき間、地面に触れた点 | `crossings`・`points_inside` が0 |

`reload_difference` は、保存した HIP を開き直して解き直したときの、点の位置の最大の差（m）です。0.0001 m を超えるとジョブは止まります。

`warnings` の言葉は、`fixed_points_moved`（固定点が動いた）、`turned_inside_out`（裏返った）、`volume_lost_over_20_percent`（体積が2割を超えて減った）、`faces_folded`、`self_intersections`、`edge_stretched_over_50_percent`、`cuts_into_collider`、`still_moving` です。

## 値の選び方

- **支柱の硬さは、速度だけで選ばないでください。** つぶれたまま止まっても `settled` は true になります。`strut_stiffness` を変えて数回試し、`volume.ratio` と `folded_edges` と `self_intersections` を比べます。足りなければ `struts_per_point` を増やします。
- 留めた所の境目で折れるときは、`pin_falloff`（強さが1から0へ下がる距離、m）か `pin_strength`（0〜1 の点属性）でやわらかく留めます。
- 自己衝突なしで解くので、`self_intersections` を必ず見てください。固定と自己衝突を一緒に使えないのは、折れて自分に触れる形で、保存した HIP を解き直すと最大 7.9 mm ずれたためです。
- 始めから衝突物に食い込んでいる形は、解いても外へ出ません。離れた位置から始めます。

## 実機で測った値（Houdini Core 17.5.460）

どれも、固定点の移動と `reload_difference` は 0 でした。

| 試験 | 支柱 | 体積比 | 折れた辺 | 自己交差 | 警告 |
|---|---|---|---|---|---|
| 球（434点）の上73点を留めて48フレーム吊る。`strut_stiffness: 300` | 397 | 1.0006 | 0 | 0 | なし |
| 細長い筒（600点）の下40点を留める。`strut_stiffness: 1`、`bend_stiffness: 0.0001` | 459 | -0.19 | 123 | 170 | 裏返り・減容・折れ・自己交差・動いている途中 |
| 同じ筒。`strut_stiffness: 300`、`struts_per_point: 2` | 596 | 0.98 | 0 | 0 | なし |
| 平たいクッション（506点）の片側を留めて台へ落とす。`strut_stiffness: 100` | 309 | 0.84 | 4 | 23 | 折れ・自己交差 |

最後のクッションに帯と金具を `shape_follow` で追従させると、金具の中の距離の変化は 0.0000001 m でした。帯は、固定した端のすぐ横で最大 110 % 伸び、`edge_stretched_over_50_percent` が出ました。土台の形が大きく動くときは、`pin_group` の端も一緒に動く場所に置くか、`pin_falloff` を長くします。

## `shape_follow` の結果（`shape_follows`）

| 見る所 | 意味 |
|---|---|
| `rigid.max_distance_change` | 硬い部品の中の、点どうしの距離の変化の最大（m）。0 に近ければ形が保たれています |
| `rigid.pieces[].max_misfit` | 硬い部品が、周りの滑らかな動きからどれだけずれたか（m）。大きいほど、境目に段差ができます |
| `pins` | 固定した端の点数と移動 |
| `joints` | 始めに `joint_distance` 以内にあった部品どうしの、始めと終わりのすき間。広がった順に並びます |
| `edges` | 辺の伸び縮み |

- 部品全体が1つの滑らかな動きに乗るので、触れ合う部品は離れません。硬い部品だけは回転と移動だけになるので、柔らかい部品とつながる所では `rigid_falloff` を付けて境目をなじませます。0 のままだと境目の辺が大きく伸びます。
- `rigid_pieces` は、`connected`（つながった部分ごと）、`whole`（グループ全体で1つ）、`name`（面の `name` 属性ごと）から選びます。別々の部品を重ねて1つの金具として動かすときは `whole` です。
- 固定した点を含む硬い部品は、丸ごと動きません。
- `locality` は、近い点をどれだけ重く見るかです（1 は広くなめらか、4 は表面に細かく従う）。
- 部品の点 × 軽い形の点は 40000000 までです。
- 衝突は計算しません。部品が軽い形や体にめり込んでいないかは、別に確かめてください。
