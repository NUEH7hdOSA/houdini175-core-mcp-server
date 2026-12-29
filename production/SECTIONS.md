# 断面を並べて部品を作る（section_loft）

`section_loft` は、断面を道筋に沿って並べると、そのすべてを通る滑らかな面を四角ポリゴンで作ります。Houdini は起動せず、ジョブ枠も使いません。

```json
{"name": "costume", "picture": true, "parts": [
  {"name": "torso", "direction": [0, 1, 0], "sides": 24, "rows": 20, "ends": ["flat", "round"], "sections": [
    {"at": [0, 0.90, 0], "width": 0.34, "front": 0.11, "back": 0.13},
    {"at": [0, 1.08, 0], "width": 0.25, "depth": 0.19},
    {"at": [0, 1.30, 0], "width": 0.33, "depth": 0.23, "power": 2.4}]},
  {"name": "sleeve", "mirror": true, "ends": ["open", "open"], "thickness": 0.003, "sections": [
    {"at": [0.18, 1.38, 0], "width": 0.12, "depth": 0.12},
    {"at": [0.40, 1.20, 0], "width": 0.10, "depth": 0.10},
    {"at": [0.58, 1.02, 0.03], "width": 0.16, "depth": 0.10}]}]}
```

| 項目 | 意味 |
|---|---|
| `at` | 断面の中心（m）。並べた中心が道筋になります |
| `width`・`depth` | 横幅と奥行き。前後で厚みが違うときは `depth` の代わりに `front` と `back` |
| `power` | 2 で楕円、4 で角の丸い箱、10 でほぼ箱、1 でひし形 |
| `outline` | 大きさの代わりに、描いた輪郭 `[x, y]` の並び。滑らかな曲線で通ります |
| `turn`・`direction` | 道筋まわりの回転（度）と、断面の向き。部品に `direction` を書くと全断面に効きます |
| `crease` | その断面で鋭く折れてよい |
| `sides`・`rows` | 周りの面数（偶数）と、道筋方向の面数 |
| `facing` | 断面の y（前）が向く方向。初期値は +z |
| `ends` | 端ごとに `flat`・`round`・`point`・`open`。`round` で丸みの高さを変えます |
| `thickness` | 内側へ厚みを付けます（端の開いた筒、またはシート） |
| `open` | 花びら・羽・マントなどのシート。`outline` は端から端までの線になります |
| `mirror` | 反対側（x を反転）に `<name>_m` を作ります |

返答では、部品ごとに点数・面数・閉じているか・体積・範囲が分かります。道筋が断面の幅より急に曲がって面が折り返すときは、`warnings` に断面の番号が出ます。胴やスカートなら `direction: [0, 1, 0]` で断面を水平に保つと直ります。

書き出すのは 2 ファイルです。

- `.glb`：`picture_compare`・`review_open` のモデル、`character_rig` の部品として使えます。
- `.obj`：四角ポリゴン・UV・部品ごとのグループを保ちます。`sop_graph_job` では `job_output` ノードに `{"job", "sha256", "format": "obj", "max_points"}` を渡して読みます。
