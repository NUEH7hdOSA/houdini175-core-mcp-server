# 体型の変化と表情を、基準とまとめて比べる（variation_check）

`variation_check` は、基準のモデルと、同じ点・面を持つほかの形（体型 0・50・100% など）を比べ、1つの報告にします。表情（モーフ）は、基準とすべての形の両方で試します。Houdini は起動せず、ジョブ枠も使いません。ファイルも書きません。

```json
{"base": {"job": "r12"},
 "states": [{"name": "w0", "morphs": {"wide": 0}, "identical": true},
            {"name": "w50", "morphs": {"wide": 0.5}},
            {"name": "w100", "file": "wide.glb", "sha256": "..."}],
 "expressions": {"happy": true, "grin": {"happy": 0.5, "aa": 0.4}},
 "fixed": [{"name": "scalp", "region": {"meshes": ["head"], "box": {"low": [-0.2, 1.6, -0.2], "high": [0.2, 1.9, 0.2]}}}],
 "attachments": [{"name": "horn on head", "part": {"meshes": ["horn"]}, "on": {"meshes": ["head"]}}],
 "crossings": [{"name": "horn and head", "a": {"meshes": ["horn"]}, "b": {"meshes": ["head"]},
                "joints": [{"low": [-0.05, 1.7, -0.05], "high": [0.05, 1.8, 0.05], "depth": 0.02}]}],
 "sway": {"on": {"meshes": ["body"]}}}
```

## 調べること

| 項目 | 内容 | 不合格になるとき |
|---|---|---|
| `states[].identical` | 点・法線・UV・ウェイト・モーフ・面・骨が基準と完全に同じか | 1か所でも違う |
| `fixed` | 動いてはいけない面 | `tolerance`（初めは 0.01 mm）より動いた点がある |
| `attachments` | 部品のうち、取り付け面の近く（`reach`）にある点が、面の同じ位置に同じ高さで乗っているか | `tolerance`（初めは 1 mm）よりずれた。浮き `lifted`、沈み `sunk`、滑り `slid` を返します |
| `crossings` | `a` と `b`（`b` がなければ `a` 自身）の面の交差 | 表面の貫通が新しくできた、`deeper`（初めは 1 mm）より深くなった、接合部が `depth` を超えた |
| `sway` | 揺れ骨の当たり形状が、体に対して基準と同じように収まっているか。揺れる骨の節が当たり形状の中から始まっていないか | 形状が `tolerance`（初めは 5 mm）より多くはみ出す・沈む、節が新しく中に入った |

形は、同じ表情を付けた基準と比べます。基準の表情は、表情のない基準と比べます。そのため、元からある交差は `continued`（継続）として出ますが、不合格にはしません。`base_crossings` に一覧があります。

## 目が閉じるか、表情を重ねても崩れないか（eyes・combine）

```json
{"base": {"job": "r12"},
 "expressions": {"blinkLeft": true, "blinkRight": true, "happy": true, "angry": true},
 "combine": {"each": ["blinkLeft", "blinkRight"], "with": ["happy", "angry"]},
 "eyes": [{"name": "left eye", "eye": {"meshes": ["eye_l"]}, "iris": {"meshes": ["iris_l"]}, "skin": {"meshes": ["face"]},
           "closed_by": ["blinkLeft", "blink", "happy"]}]}
```

- `combine` は、`each` の表情と `with` の表情を1つずつ足した組を調べます。強さはそのまま足します。組の行は `blinkLeft + happy` のような名前になり、片方だけでも不合格なら `parts_that_fail_alone` にその名前が出ます。
- `closed_by` には、その目を閉じるモーフを全部書きます。笑って目を閉じる表情も入れてください。強さの合計が1以上の行では、目が閉じていなければなりません。
- 正面（`front`、初めは `[0, 0, 1]`）から見て、皮膚に隠れていない目の広さを測ります。まぶたが穴の縁でも、閉じた皮膚でも使えます。

| 結果 | 意味 |
|---|---|
| `visible` | 見えている目の割合（基準で開いた目が1） |
| `still_open` | 閉じるはずなのに、`open`（初めは1%）より多く見える。`height` はすき間の高さ、`at` は場所。目が皮膚の前へ突き出た場所も入ります |
| `lid_too_far_forward`・`lid_too_far_back` | 閉じたまぶたの奥行きが、閉じるモーフだけのときより `depth`（初めは 1 mm）を超えてずれた |
| `closed_more_than_once` | 2つのモーフが同じ目を閉じている。数字は強さの合計。ゲーム側で片方の強さを下げるか、目を動かさない表情を別に作ります |
| `iris_deformed` | 見えている瞳の辺が `stretch`（初めは10%）を超えて伸びた、縮んだ。視線の移動や回転は数えません |

面に描いた目では、`eye` に目の面だけを `box` か `faces` で指定します。閉じても面が細い帯として残るので、まばたきだけの `visible` を先に見て、`open` をそれより少し大きくしてください。目と皮膚の交差は `crossings` に `a`（目）と `b`（顔）を書いて、同じ呼び出しで調べます。

## 交差の読み方

- `places` は、つながった交差をまとめた場所の数です。`new`（新規）・`continued`（継続）・`resolved`（解消）に分け、`list` に位置、前後の深さ、面の組の増減を返します。
- `joints` の箱の中（基準での位置）で両方の面が交わる場所は `joint`（接合部の重なり）、それ以外は `surface`（表面の貫通）です。
- `face_pairs` は、交わる面の組 `[a の面, b の面]` です。番号は 0 から数えます。GLB はメッシュごとの三角形の番号、OBJ はファイル全体の面の番号（四角形も1つ）です。GLB のメッシュに材質が複数あるときは、各プリミティブの最初の番号を `primitive_starts` に返します。
- 場所が続いていても、交わる面の組は入れ替わります。形の良し悪しは `places` で見て、直す面を選ぶときに `face_pairs` を使ってください。
- 一覧の長さは `pairs`（初めは 200、最大 5000）で変えます。入りきらない数は `pairs_not_listed` に出ます。
- `depth_is: at_least` は、深さの下限です。1つにつながった面が自分自身と交わる場所は、面1枚分の突き出しだけを測るので、いつも下限です。正確な深さは `mesh_untangle` で調べてください。

## 当たり形状

GLB の中の形状（`assembly_job` の `export.colliders`、または `VRMC_springBone`）を読みます。別に管理しているときは、`base.colliders` と `states[].colliders` に、その形での世界座標で書きます。揺れる骨は `VRMC_springBone` から読むか、`sway.chains` に `{"joints": [...], "radius": 0.02}` で書きます。

## 知っておくこと

- 静止した姿勢だけを調べます。動きの中の服は `clothes_check`、足の接地や面の裏返りは `motion_check` を使ってください。
- 点の数・順序、面、メッシュの並びが基準と違うファイルは比べられません（`cannot_compare` に理由が出ます）。
- 触れているだけの面、同じ平面で重なる面は、交差に数えません。境目は `touch` で変えられます。
- 1つのファイルは150万点・150万三角形まで、1つの交差の検査は両側を合わせて60万三角形までです。実測（Linux の Python）では、約40万三角形で状態2つを比べて、部品どうしが約20秒、メッシュ全体を自分自身と比べると約80秒でした。
- 時間切れを避けるため、200秒を過ぎたら次の行を始めず、残りを `not_done` に返します。
