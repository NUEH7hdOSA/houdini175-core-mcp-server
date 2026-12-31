# Houdini 17.5 MCP 制作ジョブのローカル配布候補

**配布前の検証用です。** WindowsのHoudini Core 17.5.460を、外部Python 3のMCPサーバーからローカルstdioで呼び出す隔離ジョブ版です。起動中のHoudiniへ接続する旧GUI試作とは別です。ツールの一覧はリポジトリの [README](../README.md) にあります。

## 動作範囲

| ツール | 入力と出力 |
|---|---|
| `sop_graph_job` | 許可された14種のSOPと標準SOPカタログ（Core 192種・Labs 25種）、最大64ノード・96接続。固定名のHIP・BGEO・OBJを新規ジョブに保存。 |
| `cop2_soil_job` | 128×128のCOP2土素材。6枚のPNG、COP2ソースHIP、サンプルデータを保存。 |
| `textured_soil_job` | 固定UVの箱または平面に土素材を割り当てたHIPを保存。 |
| `assembly_job` | 検証済みの部品を1つのHIPにまとめ、骨・スキン・モーフ・表示の組み合わせを引き継ぎ、任意でFBX・GLBを書き出す。詳しくは「部品を1つのシーンに並べる」の節。 |

ほかのツール（一覧、見積り、状態、HDA・HIP）はリポジトリの [README](../README.md) の表を見てください。

SOPの例は [平面と小物](example_field.json)、[プリミティブの人型](example_character.json)、[平面UV](example_uv_ground.json)、[箱UV](example_uv_box.json)、[押し出し](example_extrude.json)、[円柱のミラーと細分化](example_modeling.json)、[標準SOPカタログ](example_catalog.json)、[Labs SOP](example_labs.json)、[グループ選択と部分編集](example_groups.json)、[破壊とランダム化](example_fracture.json)、[VDBのSDFブーリアン](example_sdf.json)、[グループ間のブリッジ](example_bridge.json)、[超二次曲面と文字](example_text.json)、[グループの組み合わせと属性](example_attributes.json)、[部品のパックと分解図](example_pieces.json) です。ファイルのJSON全体を `sop_graph_job` の `arguments` に渡します。人型例は静的な形状で、リグ・アニメーションは未検証です。

## ローカルで試す

Windowsにインストール済みのHoudini Core 17.5.460とPython 3.12を使います。候補のファイルを、現在のユーザーが所有する書込み可能な通常フォルダーへ置きます。ドライブ直下、ジャンクション、ネットワーク共有は避けてください。MCPクライアントから、作業フォルダーを候補のルートにして `py -3.12 -B production_adapter.py` をローカルstdioのコマンドとして起動します。Houdiniやライセンスの導入・変更は行いません。

MCP初期化後、次のJSONを `tools/call` の `params` に渡します。

## COP2 土素材の呼び出し

```json
{"name":"cop2_soil_job","arguments":{"recipe":"dry_soil_v1","size":128,"seed":17}}
```

`recipe` と `size` は必須で、`seed` は0〜65535の省略可能な整数です。成果は `runs/<ジョブID>/artifacts` に保存されます。生成した素材、HIP、実行ログは候補の配布対象から外します。

軽量テストは `py -3.12 -B -m unittest discover -v` で実行できます。ツールの登録と未収録の照会の拒否も検査します。

## 起動前検査の拒否内容

`sop_graph_job` の引数が起動前検査で拒否されると、エラーコード -32602 のメッセージに、どのフィールドがなぜ通らなかったかが続きます。`error.data` には `path`（例 `nodes[0].params.points[1].y`）、`reason`、ノードの `node`・`type`・`parameter`、許容範囲（`allowed_min`・`allowed_max`・`allowed_decimals`・`limit` など）、点数見積り（`projected_points`）が入ります。ワーカーは起動していないので、そのフィールドを直して新しい要求を送ります。

## 既知の制約

ベンチのHIP・BGEOは制作ジョブv5の別試験で再読込を確認しました。標準OBJの直接読み戻し（`own_obj_reloaded`）は、2026-12-08 に通常のWindowsセッションから固定の箱ジョブで成功しました（8点・6面一致）。Codex などのサンドボックス内からこのアダプターを起動すると、Houdiniが読込変換器との名前付きパイプを開けず、ワーカーが 0xC0000409 で終了することがあります。標準OBJを使う場合はサンドボックス外で起動してください。起動済みGUIの直接編集、リグ、ゲーム本体への統合は未検証です。

[ファイル一覧](FILELIST.txt) · [ライセンスの由来と適用範囲](LICENSE-NOTICE.md) · [MITライセンス](LICENSE)

SOPワーカーは標準OBJ読み込みの直前に、ジョブ直下の OBJ-GEOIO-LOOKUP.json へ、対象OBJのSHA-256とサイズ、ワーカーPID、HOMから見えるGEOio.jsonの検索順を保存します。fixed_install_only はこのビルドの同梱規則だけが検索結果に現れたことを表します。変換器の起動・送受信・読込の結果は別に確認してください。

SOPジョブの標準読込が止まった場合、保存OBJの面角が参照する明示法線を、書き出し直前のSOPのNと照合します。面角単位の欠落、部分欠落、追加、値の変化、同じ位置での継ぎ目の違いを記録します。証拠のない古いジョブでは法線を未測定として扱います。

標準OBJの読み込みが復帰してポリゴン形状が一致した後にUV検査が失敗した場合、MCPはエラー応答でその到達点を返します。UV属性全体の欠落、U/Vの許容差超過、元の非ゼロWの欠落、W値の許容差超過を区別します。対応や値を確認できない場合はUV未確認と表示します。保存したOBJと書き出し元の属性比較は別に表示されます。


成功応答の obj_derived_bgeo_reloaded は変換後のファイルを同じワーカーが読んだかを示します。元OBJの直接読み戻しは own_obj_reloaded=false です。戻った形状のUV・法線が保持されたかは uv.named_bgeo_attribute_checks.sop_to_bgeo に記録されます。

土素材ジョブは終了後に、同じワーカーが保存した報告、HIP、生成画像を再照合します。保存したノイズ値と要求設定から6枚の128×128画像を復元し、各RGBA画素と色空間を確認します。材質付き箱・平面では3枚の参照とCOP段階の成果も照合します。確認に失敗した要求のジョブIDと詳細はローカルのPROCESS.jsonに残ります。

ワーカーの標準出力・標準エラーは、各ジョブの worker-io フォルダにバイト列として保存します。PROCESS.json または TIMEOUT.json の worker_io にルートPID、ストリームごとの総受信長とSHA-256、保存区間とそのハッシュが入ります。片側544 KiBを超える場合は先頭512 KiBと末尾32 KiBを残します。チェックポイントは省略区間も解析します。これらはMCPアダプターに届いた外側の2本のパイプで、HoudiniとOBJ変換器の間の転送量は別途観測が必要です。

SOPグラフに `normal` ノードがある場合、元のSOPに対して、標準OBJから戻った形状と保存OBJファイルの両方で全ポリゴン面角の法線を照合します。各面角に明示法線があり、すべての成分差が1e-5以内で成功します。ジョブの `artifacts/RESULT.json` に、戻った形状の測定値を `obj_normals`、保存OBJの測定値を `written_obj_normals` として記録します。後者には参照を持つ面角数と検査したファイルのSHA-256が含まれます。`PROCESS.json` の `required_obj_normals` には要求の判定が残ります。

`sop_graph_job` の引数に `"delivery": "hip_bgeo"` を加えると、同じ商用Coreワーカーが作成したHIPとBGEOをそれぞれ開き直し、座標・面・UV・明示法線を照合します。成功時は `own_hip_reloaded` と `own_bgeo_reloaded` がtrue、`own_obj_reloaded` がfalseです。各ファイルのサイズとSHA-256、UVと法線の所属、ジョブ専用の出力先を返します。既定値 `hip_bgeo_obj` は標準OBJ読み戻しを含みます。


### Standard OBJ failure evidence

For a failed standard OBJ job, the adapter compares the retained OBJ's size and SHA-256 with the same worker's observation before the standard load. A byte change can coexist with a geometric match. Missing or invalid observations leave the comparison unverified. The comparison covers the two file observations only. Converter output, pipe transfer, and geometry returned by Houdini require their own evidence.


### 標準OBJの読み込み中に例外が返った場合

隔離したSOPワーカーは、標準の `hou.Geometry.loadFromFile` が例外を返した場合に、ジョブ直下の `OBJ-LOAD-ERROR.json` へ例外の種類、HOMから取得できた個別メッセージと説明、読込直前のOBJのバイト数とSHA-256を保存します。例外の各文字列は最大2,048文字で、途中で切った項目名も記録します。元の例外を再送出するので、MCPのジョブ結果はエラーになります。

親は終了値1のワーカーについて、ジョブID、PID、読み込み段階、OBJの指紋を検査し、整合した記録の名前とSHA-256を `PROCESS.json` に残します。標準出力の段階通知が欠けても、照合できる例外記録から到達点を補えます。矛盾した通知や別ジョブの記録は採用しません。異常終了の原因やWin32 APIのエラー番号は、この記録から推定できません。


### ワーカーの設定先

各ジョブは起動前に `runs/<job>/prefs/17.5` を作成します。同梱Python・商用Core・実効一時先を確認したあと、HOMが返す実効設定先をジョブ専用フォルダと照合します。標準OBJ、HIP・BGEO、COP2、材質付きジオメトリ、独立した固定BGEO診断に共通です。`PRE_GEOMETRY.json` の `effective_preferences` に期待値・観測できたパス・照合結果を記録し、確認できない場合はジオメトリを作る前に停止します。この照合はHoudini起動後の最初の検査です。

標準OBJジョブでは、親が送信した要求のSHA-256を、同じジョブ・ワーカーPIDがジオメトリ処理前に観測した標準入力と照合します。結果は PROCESS.json または TIMEOUT.json の standard_obj_request に保存します。別の入力を受け取った場合や確認できない場合は要求を失敗とし、その出力を依頼した形状の読み戻し証拠に使いません。

texture または uvunwrap を含む標準OBJジョブでは、HOMから戻ったUVに加え、保存したOBJの各面角が実際に参照する vt を元のSOPと照合します。比較は向き付きの面と点番号の対応に従い、U/Vと非ゼロW、参照の全欠落と部分欠落を識別します。成功応答の uv.obj_roundtrip はHOMでの読込、uv.written_obj は出力ファイルに対する測定です。

隔離ワーカーの PATH は Houdini 17.5.460 のインストール先の bin を先頭にします。これにより同梱 Python の lxml が XML／XSLT 用の DLL を解決できます。この設定の有効範囲はワーカーとその子プロセスです。

SOPジョブは保存したHIPを開き直し、要求した各ノードの型・リテラル設定・入力スロット・表示／レンダー出力を照合します。バイパス・ハードロック・ソフトロック、対象パラメーターのロックやキーフレームがある場合はエラーになります。実測値は成功応答の saved_sop_graph に入ります。


### サーバーを続けて使う（アイドル時間の上限）

アダプターは、MCPクライアントが標準入力を閉じるまで動き続けます。以前の版は起動から300秒（5分）で必ず終了していたため、クライアントが5分前後で切断されていました。この固定の寿命はなくしました。クライアントを閉じれば標準入力が閉じるので、アダプターも終了します。

Vellum（`sim_cloth`・`sim_softbody`・`sim_grains`）は OpenCL で解きます。ワーカーは既定で OpenCL を CPU で動かしますが、PC によっては CPU の OpenCL で 17.5 の Vellum のプログラムを組み立てられず（ログに `clBuildProgram` の失敗が並びます）、Vellum のジョブがすべて時間切れになります。そのときはサーバーを起動するときの環境変数 `BOUNDED_MCP_OCL_DEVICETYPE` を `GPU` にすると、ワーカーが GPU の OpenCL を使います。`CPU`（または未設定・空）が既定で、それ以外の値ではアダプターは起動しません。値は起動時の環境から読み、MCPのツール呼び出しからは変えられません。

使っていないアダプターを自動で終わらせたいときは、起動時の環境変数 `BOUNDED_MCP_IDLE_TIMEOUT_SECONDS` に秒数（60〜604800）を設定します。最後の応答を返してからその秒数のあいだ要求が来なければ終了します。ジョブの実行中や承認待ちの時間はアイドルに数えません。未設定・空・`0` は上限なしです。それ以外の値ではアダプターは起動しません。値は起動時に1回だけ読み、MCPのツール呼び出しからは変えられません。VEX・HScript などの承認待ちは、これとは別に1回240秒までです。

### 実行前の見積り（sop_graph_estimate）

`sop_graph_estimate` は `sop_graph_job` と同じ引数を受け取り、Houdini を起動せずジョブ枠も使わずに、各ノードの見積り点数と上限までの余裕、出力ノードとグラフ全体の合計、ノード数と接続数を上限と並べて返します。上限を超える要求には `sop_graph_job` と同じ位置付きの拒否（`error.data.path`）を返します。`file_import`・ユーザーHDA・VEX・`remesh` などは宣言した `max_points` で数えます。

小さな形を大きめに作って後で縮める場合は、`final_check` に最終倍率を書きます：`{"scale": 0.01, "min_size": 0.00001}`（`scale` は 0.00001〜10000、`min_size` は縮小後に残ってほしい面の厚みで、単位は m、既定 0.00001）。ファイルは作業倍率のまま書き出し、検査だけをその倍率で行います。

- 見積り：生成ノード（`box`・`grid`・`sphere`・`tube`・`torus`）の値と、その後の `xform`・`subdivide` から、最終倍率での一番短い面の辺（`final_check.smallest_edge`）を計算し、三角形の高さは辺の約0.71倍まで薄くなり得るので、その分を見込んで `min_size` を下回りそうなら（`fits` が false）、元のノードを指すヒントを返します。辺の長さが値だけでは決まらないノードは `not_estimated` に並びます。
- ジョブ：cook した出力を最終倍率に縮め、ゲーム用ファイルと同じ32ビット小数に丸めてから、全部の三角形を測ります。応答の `final_check` に、`ok`、縮小後の寸法（`final_size`）、一番薄い三角形の厚み（`thinnest`）、`min_size` より薄くなった数（`too_small`）、丸めで面の向きが5度を超えて変わった数（`turned`）、重なってしまった点の数（`collapsed_points`）、該当箇所（`places`、8件まで）が入ります。もとから潰れている三角形は `degenerate_before` に分けて数えます。
- `ok` が false でもジョブは止まりません。結果を見て、分割を減らすか寸法を見直してください。
- `assembly_job` では、`scale` が 1 でない部品（または `min_size` を付けた部品）を同じ方法で測り、`parts[].final_check` に返します。`assembly_estimate` は、前のジョブの記録がある部品の縮小後の寸法を `final_size` に返します。

### AI が最初に読む手順（初期化応答の instructions）

初期化応答の `instructions` は、最初に呼ぶツール・目的別のツールの選び方・単位・承認の短いまとめ、フォルダーの状態の順に並びます（`BOUNDED_MCP_TOOL_TEXT=full` で起動したときは、その後に詳しい手順の全文が続きます）。Claude Code のように、`instructions` やツールの説明を先頭の約 2048 文字で切るクライアントがあるので、まとめとフォルダーの状態はその中に収めています。`sop_graph_job` と `assembly_job` の長い説明も、先頭に要約を置きました。切られた続きは `usage_guide` で読めます。長さは `test_usage_guide.py` で確かめています。

詳しい手順は、最初に `server_status` を呼ぶこと、ジョブの前に同じ引数で見積りを通すこと、応答を失ったら `job_result` を使うこと、そして目的ごとのツールの順番（形を作る、組み立ててリグを付けて書き出す、既存の .hip を見る・変える、HDA を使う）と、承認が要る操作です。手順に出てくるツール名と、検査が受け付けるキーが説明文と型定義に載っていることは、`test_tool_guide.py` で確かめています。

手順には、単位などの約束（長さは m、Y が上、角度は度、シミュレーションの `frame` は 24 fps での終わりのフレーム）と、目的別のつなぎ方も入っています。

- 布や袋を体に掛ける：布 → `remesh` → 留める点の `group_box` → 体を入力1にした `sim_cloth`（`drape`、`pin_group`・`attach_group`・`stitch_group`）→ 同じ体を入力1にした2つ目の `sim_cloth` で落ち着かせ、Post-Process はこちらに → `fuse`・`clean` → `delivery: hip_bgeo_glb`。
- 剛体：ピースごとに `name` → `merge` → `sim_rigid`。
- 見た目を保ってポリゴンを減らす：モデル（UV・法線付き）→ `quad_reduce`。
- LOD：`polyreduce` をつなぎ、途中の段は `exports` で書き出す。
- グループ：作ったノードの id で指し、`group_transfer` で別の形へ移す。

`sop_graph_job` の型定義では、すべてのノードの種類に説明（`description`）があり、入力0・入力1が何か（たとえば `sim_cloth` は入力1が動かない衝突物、`ray` は入力1が当てる面）を書いています。数値・メニューのパラメータには、省略したときにサーバーが使う既定値（`default`）が付き、`grid`・`group_box`・`polyreduce`・`ray`・`sim_cloth`・`sim_rigid` などの主なパラメータには意味と単位の説明が付きます。説明の元は `node_help.py` です。

### 短いツール一覧と tool_help

多くのクライアントは、すべてのツールの説明と型定義を毎回 AI に渡します。全文は約74万文字あり、そのほとんどは使わないノードのパラメータです。そこで `tools/list` には短い説明と項目の名前・型だけを載せ、残りは `tool_help` が必要な分だけ返します。`tool_help` の文は `tool_texts.py` が型定義から作るので、ノードやツールを足したときに別の文書を書く必要はありません（短い説明 `SHORT` に無いツールは、説明の最初の文を使います）。一覧の長さは `test_tool_texts.py` で確かめています。

`tool_help` の表記：`0..1` は範囲、`a|b` は選択肢、`!` は必須、`=x` は既定値、`(...)` は説明です。

### 前の要求を直して使う（base・patch・ID）

引数のある要求には、成功・失敗・拒否のどれでも `r12` のようなIDが付きます。要求の全文、応答の全文、ジョブIDを `runs/requests/` に新しい順に400件まで残すので、サーバーを再起動しても使えます。検査・承認・ジョブは、いつも書き戻した全文の要求に対して行います。

| 書き方 | 意味 |
|---|---|
| `{"base": "r12"}` | r12 の要求をもう一度。見積もりのIDを `sop_graph_job` に渡せば、そのまま実行 |
| `{"base": "cloth_drape"}` | `sop_graph_examples` の作例から始める |
| `"patch": {"wing.size": [1, 1, 1]}` | id か name が `wing` のもの（ノード、毛束、部品など）の値を変える。`nodes[3].params.size` や `render.camera.focal` も可 |
| `"wing.size*": 1.05` | 掛ける。省略されていた値は既定値から計算 |
| `"nodes+": {...}` | リストに足す。数値なら加える |
| `"render=": {...}` | 中身を混ぜずに置き換える |
| `"wing": null` | 取り除く。ノードならつながりも消える |
| `"connections.a>b": null` | a から b へのつながりを外す |
| `{"job": "r12"}` | `job` と `sha256` の代わり。合うファイルが複数あるときは `file` を足す |
| `"sha256": "2d711642"` | 読み込みフォルダのファイルは先頭8文字で足りる。中身が変わっていれば拒否 |
| `"ref:r12.chains"` | r12 の応答の一部を、引数の値として使う |

`"save_as": "small_wing"` を付けて成功した要求は、その名前で `base` に使えます（`runs/requests/named/`。自動では消えません）。

拒否の応答では、`error.message` が場所と理由、`error.data.base` が直すための元のID、`error.data.also` がほかの間違いです。場所を言わない検査の拒否は、`request_check.py` が型定義と見比べて、場所・使える項目・近い名前を補います。

`run_batch` は、手順（最大12）を順に実行します。

```json
{"steps": [
  {"tool": "sop_graph_estimate", "arguments": {"base": "r12", "patch": {"wing.size*": 1.05}}},
  {"tool": "sop_graph_job", "arguments": {"base": "$1"}},
  {"tool": "picture_compare", "arguments": {"base": "r9", "model": {"job": "$2"}}}
]}
```

失敗した手順で止まります（`keep_going` を true にすると続けます）。クライアントの時間切れを避けるため、約200秒を過ぎたら次の手順を始めず、残りの数を `not_run` に返します。`{"tool", "base", "patches": [...]}` は、同じ元に変更を1つずつ試します。

`best` を付けると、候補をサーバーの中で比べ、一番良いものだけを詳しく返します。

```json
{"tool": "sop_graph_job", "base": "r12", "grid": {"wing.size*": [0.95, 1.05], "turn.rotate": [[0, 0, 0], [0, 5, 0]]},
 "then": [{"tool": "picture_compare", "arguments": {"base": "r13", "model": {"job": "$1"}}}],
 "best": {"path": "overlap.mean", "want": "max"}}
```

- 候補は `patches` か、値の全組み合わせを作る `grid`（合計12まで）で渡します。
- `then`（最大4手順）は候補ごとに実行します。`$1` が候補、`$2` が `then` の1つ目のIDです。省くと候補自身の応答を測ります。
- `best.path` は最後の手順の全文の応答にある数値です。例：`picture_compare` の `overlap.mean`（平均）や `overlap.lowest`（一番合っていない向き）、ジョブ自身の `primitives`（`want` は `min`）。
- 応答は `best`（変更、値、短い応答、元との差 `delta`、元より良いか `beats_base`）と、`others`（ほかの候補のIDと値だけ、良い順。`n` は渡した順番）です。
- 元の値は、`base` が同じツールの成功した応答で、測るのに Houdini のジョブが要らないときだけ出ます。
- 失敗した候補は飛ばします。ジョブ枠が尽きたとき、または最初の2つが同じ理由で失敗したときは止まり、残りを `not_run` に返します。ジョブを使うツールでは、候補1つにつき1枠を使います。

実測（o200k の数え方。クライアントやモデルにより異なります）：

| 場面 | 変更前 | 変更後 |
|---|---|---|
| ツール一覧 | 204,732 | 7,363 |
| 初期化応答の案内 | 7,661 | 522 |
| 24束の髪の1束だけを5回直す（要求と応答） | 34,716 | 325 |
| 見積もりの後の実行の要求（布の作例） | 370 | 6 |
| `server_status` の応答 | 3,886 | 221 |
| 髪の束の幅を5通り試して画像と比べ、一番良いものを選ぶ（要求と応答） | 7,785 | 533 |

変更後は、使うノードの項目を `tool_help` で読む分（6種類で約1,400）が加わります。

短い応答は `reply_text.py` が作ります。成否、ID、警告（どの階層にあっても集めます）、主要な数値を残し、検証の証拠・ハッシュ・決まり文句・長いリストを省きます。省いた場所は `more` に出るので、`job_result {"id", "path"}` で読めます。自分用の短い形が要るツールは、モジュールに `compact(value)` を置きます。`response: "full"` か、起動時の `BOUNDED_MCP_REPLY=full` で全文になります。

### 目的別の手順を読む（usage_guide）

`usage_guide` は Houdini を起動せず、ジョブ枠も使いません。引数なしで、進め方（`steps`）、目的の一覧（`topics`）、間違えやすい決まり（`rules`）、承認が要る操作（`approval`）を返します。`{"topic": ...}` で 1 つの目的の手順を返します。目的は `geometry`・`large_mesh`・`cloth`・`softbody`・`rigid`・`fit`・`lod`・`groups`・`textures`・`render`・`assembly`・`proportions`・`check_files`・`weights`・`parts`・`sections`・`expressions`・`skin`・`hip`・`hda`・`folders` です。`{"topic": "sop_graph_job"}` と `{"topic": "assembly_job"}` は、そのツールの説明の全文を返します。`assembly` と `assembly_job` には、`assembly_job` の要求のひな形（`request_template`）が付きます。ファイル名・ハッシュ・ジョブID・骨の名前を自分のものに変えてから `assembly_estimate` に渡してください。

### 作例（sop_graph_examples）

`sop_graph_examples` は Houdini を起動せず、ジョブ枠も使いません。引数なしで作例の一覧を、`{"name": ...}` で手順（`steps`）、自分の形に合わせるときに変える所（`adapt`）、そのまま `sop_graph_estimate` を通る要求（`request`）を返します。作例は `cloth_drape`（布を体に掛けて落ち着かせ、整えて GLB）、`cloth_pinned`（体の上に置いた布の後ろ端を留めて、前へ垂らす）、`cloth_attach`（スカートのような筒の上端を体に貼り付けて厚みを付ける）、`cloth_stitch`（2枚の布の一辺を縫い合わせて落とす）、`cloth_layer`（軽い布で解いてから伸びを戻す）、`body_hang`（上を留めて吊ったかたまりに、金具付きのベルトを追従させる）、`rigid_drop`（箱と球を落として当たりを報告）、`lod`（PolyReduce を2段つなぎ、途中の段を OBJ で書き出す）、`group_transfer`（もう一方の形と接している所をグループにして消す）、`surface_fit`（輪を手足の周りに沿わせて、全周のすき間を読む）、`pbr_textures`（端がつながる albedo・normal・ORM の3枚の PNG）です。体の代わりには箱を使っています。どの作例も見積りをヒントなしで通ることを `test_recipes.py` で確かめています。

### 見積りのヒントと、グループ指定の拒否

`sop_graph_estimate` の結果には `simulations` と `hints` が入ります。`simulations` は、シミュレーションのノードごとの終わりのフレームと秒数（24 fps）、入力1の衝突物の有無、布・ソフトボディでは入力の点数と、点数 × `frame` ≤ 150000 から決まる `frame` の上限（`max_frame`）、`sim_rigid` では `frame` × `substeps` から決まるピースの数の上限（`max_pieces`）、`sim_cloth` ではジョブの中で点があるか確かめるグループです（空だと、Houdini を起動したあとで止まり、ジョブ枠を使います）。`hints` は、通るけれど意図と違いそうな指定を、場所（`path`）付きで返します。

- `polyreduce` で、`target` が割合なのに `count` を書いた（またはその逆）。
- `sim_rigid` の `pieces: name` の上流に、`name` 属性を作るノードがない。
- 衝突物のある `sim_cloth` の後の2つ目の `sim_cloth` に衝突物がない（落ち着かせる間に体から落ちます）。
- `pin_group` と `attach_group` を両方使った。

グループを指すパラメータ（`pin_group`・`group` など）が上流のグループのノードを指していないときの拒否には、場所（例：`nodes[4].params.pin_group`）と理由（そのノードがグループを作らない、上流にない、など）と、そこで使えるグループのノードの id が入ります。

### スキン付き GLB どうしの差を調べる（compare_skinned）

`compare_skinned` は Houdini を起動せず、ジョブ枠も使いません。`base` と `target` には、読み込みフォルダの .glb（`{"file", "sha256"}`）か、検証済みの `assembly_job` が書き出した .glb（`{"job": ジョブID, "sha256": 応答の export.files にあるハッシュ}`）を渡します。ほかのツールで書き出した GLB も読めます（primitive ごとに別の頂点配列、複数のスキン、`mesh.extras.targetNames` のモーフ名）。

メッシュは同じ名前どうし（または `meshes` の組）で、頂点は番号順（`match: "index"`）か、静止時の位置がいちばん近いもの（`match: "position"`、`match_tolerance` 以内、同じ位置の縫い目は法線と UV で決めます）で組にします。メッシュごとに、次の量の最大の差、その頂点（両方のファイルでの番号と、primitive とその中の頂点番号）、許容差（`tolerance`、既定 1e-5）を超えた数を返します。

- `rest_position`：ファイルに入っている静止時の位置（スキン付きメッシュはバインドの空間）
- `rest_skinned`：ウェイト × 関節のワールド × 逆バインドで動かした静止時の位置。関節の軸が違っても、逆バインドがそれに合っていれば同じになります
- `morphs`：モーフごとのオフセット（モーフ単独）
- `weights`：骨の名前ごとのウェイト（頂点の合計に対する割合）
- `posed_skinned`：`pose`（最大 16 本。骨の head を中心にワールドの X・Y・Z の順に回し、下の骨にも伝えます）をかけたときの位置。同じワールドの回転なので、関節の軸が違うファイルどうしでも比べられます

関節ごとには、ワールドの静止時の行列と逆バインド行列の差、親の違いを返します。全体の `within_tolerance` は、すべてが許容差以内で、片方にしか無いメッシュ・関節・モーフが無いときに `true` です。

### 骨の位置だけを変えた結果を確かめる（compare_rebind）

`compare_rebind` は、同じスキンを別の骨の位置に付け直したときに、骨だけが動いたかを確かめます。Houdini を起動せず、ジョブ枠も使いません。引数は `compare_skinned` と同じ `base`・`target`・`match`・`meshes` などです。`compare_skinned` では骨の移動が差になりますが、こちらは骨の移動を正しい変化として扱います。次をまとめて返します。

- `positions_unchanged`：元の頂点の位置と、静止時のスキンの位置が変わっていないか（最大の差と、その頂点）
- `joints.changed`：ワールドの静止時の行列が変わった関節。変更前後の行列（`world_base`・`world_target`）、head の移動量、回転量、その関節に付いている頂点の数
- `influences_unchanged`：非ゼロの影響（どの関節に付いているか）と、その割合が同じか
- `joints.stale_binds`：関節は動いたのに逆バインドが古いままのもの。このとき頂点は静止時の位置からずれます
- `vertices`：元の位置と、両方のファイルの影響と重み。`vertices` で頂点を指定できます（256 個まで）。指定しないときは、動いた関節の影響が大きい 16 個です

骨が 1 本以上動き、ほかがすべて同じなら `only_bones_moved` が `true` です。

### 動きの中で接地と面の折り返しを調べる（motion_check）

`motion_check` は、スキン付き GLB を動きの各時点の姿勢にして測ります。Houdini を起動せず、ジョブ枠も使いません。動き（`motion`）は次のどれかです。

- `{"animation": 名前}`：GLB に入っているアニメーション。省くと最初のものを使います。`from` で、関節名が同じ別の GLB を指定できます。`fps`（既定 24）で時点を決めます
- `{"file", "sha256"}`：読み込みフォルダの .json。`{"joints": [関節名], "times": [秒], "matrices": [時点][関節][16個]}` の形です。ゲームエンジンの再生中に記録した行列を渡せます
- 同じ 3 つのキーを引数に直接書く（要求は 32,768 バイトまでなので、短い動き向けです）

行列は `space`（`world` か `local`）と `matrix_order`（`column_major` か `row_major`）で読み方を指定します。向きが逆に見えるときは断ります。

- `ground`：地面に付くはずの頂点の集まり（足ごとなど）。時点ごとに、いちばん低い頂点の地面からの高さを返します。負の値は地面より下です。`support` は、すべての集まりの中でいちばん低い値です
- `faces`：調べる面の集まり（肩や膝など）。時点ごとに、関節が運ぶ向きに対して裏返った面（`turned_over`、法線の内積が負）、90 度を超えて折れた辺（`folded_edges`）、面積のない面（`zero_area`）を数えます
- `determinant`：関節の回転行列式の最小と最大。回転なら 1、反転していれば負です

頂点の集まりは、`mesh` と、`joints`（その骨の割合の合計が `min_weight` 以上）、`vertices`（番号の範囲）、`box`（静止時の位置の箱）で選びます。`findings` に見つかったことの名前、`summary` に最悪の時点と、その頂点・面・関節が入ります。1 回に 240 時点、（頂点数＋面数）×時点数で 200 万までです。モーフは反映しません。

### 参考画像と比べる・線を写す・骨を付ける・髪を作る・部品を差し替える（picture_compare・picture_trace・character_rig・hair_locks・character_swap）

どれも Houdini を起動せず、ジョブ枠も使いません。手順・引数・測った精度・できないことは [CHARACTER_FROM_PICTURES.md](CHARACTER_FROM_PICTURES.md) にあります。

### 大きなモデルの一部だけを、同じ頂点順で変形する（mesh_deform）

Houdini のジョブに入らない大きさの GLB・OBJ（150万点・150万三角形、256 MB まで。骨の数の上限はありません）でも、選んだ範囲の点だけを動かし、元の番号に戻します。Houdini を起動せず、ジョブ枠も使いません。変わるのは、範囲の点の位置と、その周りの法線だけです。

1. `{"model": {...}}` だけで呼ぶと、メッシュの名前・点数・大きさと骨の名前を返します
2. `edits` を付けると、上から順に変形して新しいファイルを書きます

```json
{"model": {"file": "body.glb", "sha256": "..."},
 "edits": [{"do": "inflate", "by": 0.01, "region": {"meshes": ["body"], "sphere": {"center": [0, 1.2, 0.1], "radius": 0.15}}},
           {"do": "smooth", "times": 5, "region": {"sphere": {"center": [0, 1.2, 0.1], "radius": 0.2}}}],
 "hold": [{"box": {"low": [-1, 1.3, -1], "high": [1, 2, 1]}}]}
```

- `do`：`move`（移動）・`rotate`（回転）・`scale`（拡大縮小）・`inflate`（面の外側へふくらませる。負の値は内側）・`smooth`（ならす）・`put_back`（下の説明）
- `region`：`meshes`・`box`・`sphere`・`path`（線の周り）・`points`（頂点番号の範囲）・`bones`（その骨のウェイトの分だけ動く）を組み合わせ、すべてに当てはまる点を選びます。`seed` は、その場所とつながった面だけに絞ります
- `fade`：範囲の端から何メートルかけて変形を強めるか。省くと、箱は短い辺の4分の1、球と線は半径の半分です。範囲が面を切らないとき（部品を丸ごと選んだとき）は 0 です
- `hold`：何があっても動かさない範囲
- 同じ場所に重なる頂点（UVの切れ目、角の立った辺）は必ず一緒に動くので、継ぎ目は開きません

書いたファイルは読み直し、元のファイルと比べます（`checked`）。面・UV・頂点色・ウェイト・モーフ・材質・アニメーション・骨のどれかが違うとき、または範囲の外の点が少しでも動いたときは、ファイルを残さず断ります。`turned_faces` は折れ返った面の数です。

スカルプトや曲げなど、自由な変形は Houdini と組み合わせます。

1. `take` に範囲を書くと、その部分だけの小さな OBJ を書きます（Houdini に渡せるのは 20,000 点まで）
2. `sop_graph_job` で、`job_output`（`format` は `obj`）に読み、点と面を保つノードで変形し、`delivery` を `hip_bgeo_obj` にします
3. 同じモデルに `{"do": "put_back", "part": {take の job と sha256}, "result": {そのジョブの ID と geometry.obj の sha256}, "fade": 0.02}` を送ると、動いた分だけを元の頂点番号に足します。点の数か面が変わっていれば断ります

できないこと：FBX・BGEO の直接の読み書き、圧縮した GLB、点や面の追加・削除。モーフの差分は元の値のままなので、大きく拡大した場所では表情の動きが相対的に小さくなります。接線（TANGENT）も元のままです。

測った値（Linux の Python）：30万点・60万三角形・300骨の GLB で3,207点の変形が約8秒、74万点・148万三角形で約21秒（メモリ約3 GB）。

### メッシュが自分自身を突き抜ける場所を直す（mesh_untangle）

`{"model": {...}}` で、メッシュの面どうしが突き抜けた数と、場所・深さを返します。`"fix": true` を付けると、埋まった点と相手側の点を半分ずつ外へ動かし、周りの点をなめらかに付いて行かせた新しいファイルを書きます。変わるのは点と法線だけです（法線は動いた面の向きに合わせて回し、離れた場所の法線は元のまま残します）。

- `gap`：両側の間に残すすき間（メートル）。`most`：点が動いてよい最大の距離（初めはモデルの大きさの5%）
- `model.meshes`・`model.box`：調べて動かす範囲
- 1つのメッシュの、つながった面どうしだけを見ます。ボタンのように離れた部品のめり込みも数えるときは `separate_pieces` を `true` にします
- 別のメッシュどうし（体と服など）は `clothes_check` を使います。静止した姿勢だけを調べます
- 厚みの薄い布が粗い面で折れ重なった場所は、押し分けるすき間がなく、残ることがあります（`crossings_left`・`left`）。面を細かくするか、その場所の形を先に直してください

測った値（Linux の Python）：50万三角形の検出は約25秒。人体の太ももの重なり（7,707三角形、190か所、深さ約4 cm）は6回で0になりました。

### 体型の変化と表情を、基準とまとめて比べる（variation_check）

同じ点と面を持つ複数の形やモーフを基準と比べ、完全一致・固定した面・取り付け面・交差の変化・揺れ骨の当たり形状を1回で調べます。使い方と限界は [VARIATIONS.md](VARIATIONS.md) にあります。

### 変わった配列だけを受け取り、ほかが同じか確かめる（array_changes）

`{"base": 前のファイル, "target": 後のファイル, "expected": ["face.POSITION", "face.morph.*"]}` で、2つの GLB（または OBJ）の配列を1つずつ数値で比べ、変わった行だけを返します。

- 比べるもの：メッシュごとの点・法線・UV・色・骨番号・ウェイト・面・モーフ、逆バインド行列、アニメーションの時刻と値。配列でないもの（ノード、画像を含む材質、付加情報）も比べて `other_changes` に返します。
- `expected` は変わってよい配列です。`*` は任意の文字、`{"array": "face.POSITION", "rows": [[100, 250]]}` は行の範囲です。ほかが変わっていれば `unexpected` を付けて `ok` を `false` にします。`[]` なら、何も変わっていないことを確かめます。
- `changed[n].values` は `[行番号, 数値...]` です。`give` を `difference` にすると、後から前を引いた差になります。短い応答では件数と範囲だけが出るので、`job_result` の `path` に `changed[0].values` を書いて読みます。
- `rows`（初めは200）は応答に入れる行の数です。`write` を `true` にすると、変わった行を全部 `changes.json` に書きます。
- 多数のファイルをまとめて調べるときは、`{"pairs": [{"base": ..., "target": ...}, ...]}` を使います（32組まで）。ファイルごとの名前と識別子（SHA-256 の先頭8文字）と、変わった部位だけの短い一覧が返ります。
- 行の番号で組にします。点の順番が変わったファイルは `compare_skinned` の `match: position` で比べてください。間を空けて並べた配列（interleaved）や sparse の配列を持つ GLB は読めません。

### 装備の骨が本体に合うか調べる（skeleton_check）

`{"body": 本体の GLB, "equipment": [装備の GLB, ...]}` で、装備が持っている骨を本体の骨と名前で組にし、合わないものと影響するメッシュを返します。本体のファイルに別のスキンがあれば、それも調べます。ファイルは変えません。

| `problems` | 意味 |
|---|---|
| `missing_in_the_body` | 本体にない名前。`probably` は名前がほぼ同じ骨、`same_place_as` は同じ位置の骨 |
| `two_joints_with_this_name` | 1つのスキンに同じ名前の骨が2つある |
| `other_parent` | 親の骨が違う（装備が途中の骨を省いただけなら数えません） |
| `other_place`・`other_turn_or_size` | 初期位置、向き・大きさが違う |
| `other_bind` | 逆バインド行列だけが、ほかの骨とそろっていない |

`meshes` には、装備を本体の骨に付けたときに動いてしまう頂点の数と最大の距離（`largest_jump`）、本体にない骨に付いた頂点の数が出ます。名前をわざと変えているときは `rename` に `{"装備の骨": "本体の骨"}` を書きます。ウェイトのない骨の違いは一覧に出ますが、不合格にはしません。

### 動作中に部品どうしが当たる場所を調べる（motion_contacts）

`{"skin": GLB, "parts": ["coat", {"mesh": "body", "name": "forearm", "follows": ["LeftForeArm"]}], "motions": ["walk"]}` で、部品の組ごとに一番ひどい瞬間を1件ずつ返します。

- 部品はメッシュの名前か、その一部です。一部は `materials`、`follows`（半分より多く従う骨）、`box`（初期姿勢での範囲）、`faces`（面番号の範囲）で選びます。`pairs` を書かなければ、すべての組を調べます。
- 動作は `clothes_check` と同じで、用意された動き、GLB のアニメーション、ゲームなどで記録した骨の行列を使えます。
- `contacts` には深さ、時刻、場所、両方のメッシュの三角形番号、従う骨、当たっている時間帯が入ります。当たらない組は `clear` に名前だけが出ます。
- 初期姿勢から重なっている組は `crossing_at_rest` に分けて出し、`deeper`（初めは 2 mm）より深くなったときだけ数えます。
- 調べた時刻の間に起きたことは分かりません。速い動きでは `fps` を上げてください。モーフは反映しません。

- `crossing_faces` は、その時刻に交差している面の数（両方の部品）です。`first` には、最初に当たった時点の時刻・深さ・面の数が入ります。
- `before` に直す前の GLB を渡すと、同じ動作で両方を調べ、変わった組だけを `new`・`worse`・`better`・`gone` に分けて返します。

### 面に投影した形の傾きと隙間を、投影の前後で比べる（projection_check）

`{"before": 投影前, "after": 投影後, "regions": [{"name": "collar", "part": {"meshes": ["collar"]}, "on": {"meshes": ["body"]}}], "gap": [0.001, 0.004]}` で、同じ面を前後の両方で測ります。

- 前後のファイル（GLB か OBJ）は、点と面の順番が同じ必要があります。投影先の面が `after` に入っていなければ、`surface` に別のファイルを渡します。
- `lean` は面とその下の表面の角度、`gap` は表面からの距離（内側は負）、`turned` は投影で回った角度、`area` は面積の比です。
- `found` は原因で分けます。`tilted_already`・`too_near_already`・`too_far_already` は投影元から、`tilted_by_projection`・`too_near_by_projection`・`too_far_by_projection`・`lost_its_area` は投影で生じたものです。それぞれ一番ひどい面を3つまで返します。
- 立体的な飾りの側面は、投影元でも傾いています。そのため `tilted_already` だけでは不合格にしません。

### 肌を透ける光をゲームで見せる（skin_light）

耳や指を光が透け、影の境目が柔らかく暖かい色になる肌を、完成した GLB から作ります。Houdini は起動せず、ジョブ枠も使いません。

1. `{"skin": GLB}` だけで呼ぶと、メッシュと材質の一覧が返ります。
2. `{"skin": GLB, "meshes": ["face", "body"]}` のように、肌の部分を `meshes` か `materials` で指定します。
3. 返ってくる3つのファイルを Godot のプロジェクトに置きます。`skin_light.gd` を付けたノードを足し、`sun`（DirectionalLight3D）・`model`・`material`（`skin_light.tres`）を選びます。

- GLB には、点ごとの体の厚みと曲がり具合を2つ目の UV として書き込みます。骨・ウェイト・モーフ・材質・ほかの配列が同じことは、読み直して確かめます。2つ目の UV がすでにあるファイルは、`replace_uv2: true` のときだけ上書きします。
- `look`：`natural` は滑らかな陰影で、寸法も実物どおりです。`anime` は2色の塗り分けに暖かい境目の帯が付き、効果を強めにします。
- `tone`（`light`・`medium`・`dark`・`blushing`）で、肌の中の光の進み方を選びます。肌の色そのものはモデルの色のままです。
- 実物の寸法では、効果の幅は数ミリです。`softness` を上げると広がり、`thickness_scale` を下げると厚い耳でも透けます。一番薄い所でも光が通らないときは、応答の `warnings` に目安の値が出ます。
- 寸法はメートルとして読みます。形を変えるツールは厚みを測り直さないので、最後に使ってください。点は15万個までです。
- 太陽は1つを想定しています。Compatibility 描画では影の計算位置を変えられないため、透ける光は手前の物で遮られません。また `anime` では、周囲の光を足さずに塗ります。
- Godot 4.5.1 の Forward+・Mobile・Compatibility で描いて確かめました。計算は symplect3d（MIT）の方法に従っています（`LICENSE-NOTICE.md`）。

### ウェイトと骨の位置だけを変える（skin_update）

形・法線・UV・モーフ・材質を変えずに、ウェイトと骨の初期位置だけを変えた GLB を書きます。

- `weights`：`{"mesh": "body", "rows": [[頂点番号, {"骨": 割合}], ...]}`、または `{"mesh": "body", "from": 別の版のGLB}`。`from` は、ほかのソフトで直したファイルからウェイトだけを受け取ります。点の数・順番・位置が同じことが条件です。
- `joints`：`{"joint": "LeftLeg", "move": [0, 0.01, 0]}`、`to`（位置）、または `{"from": 別のGLB}`。逆バインド行列を合わせるので、初期姿勢の形は動きません。アニメーションの移動の値も同じだけずらします。
- 書いたファイルを読み直して元と配列ごとに比べ、頼んでいない所が1つでも違えば、または初期姿勢で点が `rest_tolerance`（初めは 0.1 mm）より動けば、ファイルを残さず断ります。
- 骨の向きの変更、追加、改名はしません。

### 動きの中で服が体を突き抜けないか調べて直す（clothes_check）

`clothes_check` は、スキン付き GLB の体と服を、歩く・跳ぶ・しゃがむなどの姿勢にして、服や装飾が体を突き抜ける場所を返します。`fix` を付けると、突き抜けた頂点に下の体のウェイトを移し、服が覆っている体の面を必要な分だけ取り除いた新しい GLB を `runs/<ジョブ>/artifacts/export/` に書き、読み直して再検査します。書き出しフォルダがあれば、そこにもコピーします。Houdini を起動せず、ジョブ枠も使いません。使い方と限界は [CLOTHES_IN_MOTION.md](CLOTHES_IN_MOTION.md) にあります。

### 外部で測った値と画像の差をまとめる（measurement_report）

`measurement_report` は、ゲームエンジンなど、このサーバーの外で測った値を、対象のファイルと結び付けて 1 つの報告にします。Houdini を起動せず、ジョブ枠も使わず、ファイルも書きません。

- `files`：対象のファイル。読み込みフォルダのファイル（`{"name", "file", "sha256"}`）か、検証済みのジョブが作ったファイル（`{"name", "job", "sha256"}`、`render.png` など）です。SHA-256 をもう一度照合します
- `images`：同じ大きさの PNG の組。違う画素の数と割合、最大と平均の差、シルエットの重なりを返します。シルエットは `mask` で決めます（`alpha`、明るさの `brightness`、背景色からの距離の `background`）。`in_both`・`only_in_base`・`only_in_target`・`overlap`（両方にある画素 ÷ どちらかにある画素）、囲む箱と重心のずれが入ります
- `measurements`：外部で測った値。数値か、2 次元・3 次元の目印の座標です。`expected` と `tolerance`（座標では距離）、または `min`・`max` と比べます

`max_different_share`・`min_overlap` などの上限を付けた項目が外れると、`outside_limits` にその名前が入ります。値そのものが正しく測られたかは、このサーバーでは確かめられません。PNG は 8 ビットか 16 ビットで、1 枚 210 万画素（1920×1080 が入る大きさ）までです。

### 操作を変えて、まとめて組み直して書き出す（assembly_controls_job）

`assembly_controls_job` は、体の比率を変える操作（コントロール）を宣言して、条件ごとに組み直し・キャプチャのやり直し・書き出しを 1 回の呼び出しで行います。

- `assembly`：`assembly_job` の引数（`rig.skeleton`、スキン付きの部品、GLB の書き出しが必要。`rig.parametric` と `add_chains` は付けません）
- `controls`（16 個まで）：`{"name", "min", "max", "default", "drives": [{"bone", "head": [dx, dy, dz], "tail": [dx, dy, dz], "section": ds}]}`。値が既定から 1 増えるごとに、骨の head・tail をそのベクトル（m）だけ動かし、太さの倍率を ds だけ変えます。同じ骨を動かす操作は足し合わせます
- `mirror`（任意）：`rig.parametric.mirror` と同じ
- `conditions`（1〜3 個）：`{"name", "values": {操作名: 値}}`。書かない操作は既定の値です

条件ごとに `rig.parametric` の表（`head_offset`・`tail_offset`・`sections`）を作り、それぞれを 1 つの `assembly_job`（新しい Houdini のプロセス）として走らせます。既定の値で最初に 1 回、条件のあとにもう 1 回走らせるので、Houdini は最大 5 回起動します（呼び出しは 1 回、ジョブ枠も 1 つ。数分かかります）。最初の Houdini を起動する前に、すべての条件の表と入力を検査します。

走らせたあと、Houdini を使わずに、各条件の GLB を既定の GLB と `compare_skinned` と同じ方法で比べ、頂点とモーフごとのいちばん大きい変化を `against_defaults` に返します。最後の既定の回は最初の回と、すべての頂点の位置（静止時とスキン後）、すべてのモーフ、すべてのウェイト、すべての関節の行列で 1e-9 以内に一致しなければなりません。一致しないとき（前の条件のキャプチャやモーフが残ったとき）は失敗にします。条件ごとの `job_id` でそれぞれのファイルを使えます。

### サーバーの状態と、応答を失ったときの結果照会（server_status と job_result）

`server_status`（引数なし）は Houdini を起動せず、ジョブ枠も使いません。`server_instance`（サーバープロセスごとに新しい値）と `process_id`、`started_at`、`uptime_seconds`、この照会の前のアイドル秒数、`idle_timeout_seconds`（`null` は上限なし）、ジョブ枠の上限・使用数・残り、直近のジョブ（ツール名、`request_sha256`、成功か失敗か、ジョブID）を返します。`server_instance` が前と同じならサーバーは再起動していないので、切断はクライアント側の問題と判断できます。サーバーは1回に1つの呼び出しだけを処理するため、この応答が返った時点で実行中のジョブはありません。

動いているコードと使える機能も返します。`code.sha256_at_start` は `FILELIST.txt` に載っているファイルの起動時のハッシュです。`code.git_commit_at_start` は、Git の作業フォルダーから起動したときのコミットです（コマンドは実行せず、`.git` のファイルを読むだけです）。`code.changed_on_disk_since_start` が `true` のときは、起動したあとでファイルが更新されています。このプロセスのツール定義と検査は古いので、MCP サーバーを起動し直してください（クライアントで接続し直します）。`tools` はこのプロセスが出しているツール名です。`features` は、assembly_job の部品・書き出し・chain_weights とシミュレーションのノードが受け付けるキーと、`textures` で使えるノードの種類で、検査に使う定義から作ります。新しい機能を使う前に、ここに目的のキーがあるかを確かめられます。パスやファイル名は含みません。

`limits` には、ツールごとの上限が入ります（`sop_graph_job` のノード数・接続数・点数・シミュレーション数、`assembly_job` の部品数・点数・骨・鎖・モーフ・バリアント数、`compare_skinned` の頂点数、`hip_edit_job` の変更数、要求1行のバイト数など）。`seconds` は、そのジョブを止めるまでの秒数です。どの値も、要求を断る検査と同じ定数から作るので、表の値ちょうどまでは通り、1つ多いと断られます。大きい作業を分けるときは、先にここを見てください。

`libraries` には import・hip・hda・export・labs の各フォルダーについて、`enabled`、`readable`、`state` と、ユーザーが先にすべき対応（`action`）が入ります。`state` は `ready`、`directory_unset`（環境変数が未設定）、`not_absolute`、`not_found`、`not_a_directory`、`not_a_file`、`access_denied`（読み取り権限なし）、`not_writable`（export のみ）、`scan_failed`（一覧を取れない）のどれかです。パスやファイル名は含みません。同じ内容の要約が初期化応答の `instructions` と、`list_import_files`・`list_hip_files`・`hda_library_job` の説明文の末尾にも入ります。

export は、書き出したファイルの写しを受け取るためのフォルダーです。未設定でも制作ジョブは動き、ファイルはサーバーの作業フォルダーに残ります。後の呼び出しでは `job` と `sha256` で指定できます。

### このセッションだけフォルダーを切り替える（session_library）

使用者がサーバーを起動するときに、切り替えてよいフォルダーを `BOUNDED_MCP_IMPORT_DIR_CHOICES`（hip・hda・export は `BOUNDED_MCP_HIP_DIR_CHOICES` などの同じ形）に `名前=絶対パス|名前=絶対パス` で並べておきます。AI は `session_library` に `{"library": "import", "choice": "名前"}` を渡します。パスは渡せず、一覧にない名前は `unknown_choice` で断ります。クライアントの承認画面（MCP elicitation）に、そのフォルダーのパスが出ます。使用者が許可したときだけ切り替わります（`BOUNDED_MCP_LIBRARY_AUTO_APPROVE=1` で起動したときは画面なし）。フォルダーが `ready` でないときは何も変えずに状態の名前を返します。承認画面を出せないクライアントでは `no_approval_prompt` で断ります。

切り替えたあとは、一覧ツール・ジョブ・`server_status` が同じフォルダーを使います。`server_status` の `libraries.<名前>` には `source`（`start_setting` か `session_choice`）、`session_choice`、`choices`（並べた名前だけ）が入り、パスは入りません。`choice` に `null` を渡すと起動時の設定に戻ります。選んだフォルダーはこのプロセスの中だけのもので、サーバーが終わると消えます。Houdini は起動せず、ジョブ枠も使いません。

`list_import_files` と `list_hip_files` がフォルダーを使えないときは、`{"error": "access_denied", "library": "import", "action": ..., "started_houdini": false}` のような JSON を返します。個々のファイルが読めないときは、そのファイルの項目だけが `"readable": false, "error": "file_unreadable"` になります。この2つと `server_status`・`job_result` はジョブ枠（1プロセス6ジョブ）に数えません。枠を使い切ったときは `job_budget_exhausted` を返します。

ジョブの応答にはすべて `request_sha256` と `server_instance` が入ります（JSON の応答はその中に、文字列の応答は最後の行に）。値は `{"arguments": 引数, "name": ツール名}` をキー順・空白なし・UTF-8 の JSON にした SHA-256 なので、クライアントが送信前に計算することもできます。応答を受け取れなかったときは、同じジョブを送り直す前に `job_result` にこの値を渡すと、終わっていれば同じ結果が返り、終わっていなければ `status: unknown` が返ります。結果はこのサーバープロセスのメモリーに直近32件だけ残り、再起動すると消えます。

### MCP要求の再送と一括送信

同一セッションの要求IDには、未使用の整数または文字列を指定します。すでに受け取ったIDで制作ジョブを再送すると、ワーカーの起動前にエラー `-32600` を返します。失敗後もこのIDは使用済みです。別セッションでの重複検出や過去の結果の再配信は行いません。

初期化は単独の要求で行います。初期化後のJSON-RPCバッチは配列内の順序で処理し、応答を1つの配列にまとめます。通知だけのバッチは応答を返しません。制作ジョブの実行枠はセッション内で共通です。[MCP 2025-03-26](https://modelcontextprotocol.io/specification/2025-03-26/basic)


### 標準OBJから返った形状の再照合

標準の `hou.Geometry.loadFromFile` が返した点座標と面の頂点番号を、ワーカーが `obj-returned-mesh.json` に保存します。親は終了後にジョブ・PID・保存OBJの指紋を確認し、書き出し元の座標と向き付きの面を再照合します。対象範囲内の成功応答には、この計測とワーカーの報告の一致が必要です。`PROCESS.json` の `returned_mesh_replay` に判定が残ります。記録が欠けた場合、ネイティブ呼び出しの復帰はこの方法では確認できません。

追加の記録は65,536面角までです。それを超える形状では保存OBJの実際の面角数を確認し、`outside_replay_limit` と記録して従来のワーカー検証を適用します。HIP・BGEO専用の要求は引き続き標準OBJを読み込みません。


### 長いWindows作業フォルダ

新しいジョブの作業パスが258 UTF-16コード単位を超えると、アダプターはWindowsが返す既存の短いフォルダ名を照合します。同じディレクトリを指すことを確認できた場合、その表記でワーカーと専用の設定・一時フォルダを起動します。応答の成果パスには元の展開先と32桁のジョブIDを使います。利用できる短い表記がない場合は、ワーカーを起動する前に理由を返します。

標準OBJを含むジョブでは、ワーカー終了後に親プロセスが保存OBJのバイト列を開き、同じジョブ・PIDの書き出し元と照合します。座標、点共有、全ポリゴンの接続と巻き順、最大座標差を照合した結果は `saved_mesh_replay` に入ります。読み戻したHOM形状の再照合は `returned_mesh_replay` に記録します。


UVまたは法線を要求した標準OBJジョブでは、親プロセスが保存OBJの各面角に割り当てられた値と、書き出し前のSOP記録を照合します。結果は `saved_mesh_replay.attributes` に保存します。SOP記録が容量制限で値を省略した場合、保存面角の参照数を検査し、`coverage_only_source_limit` と記録します。この場合の成分値の検査はワーカー側で行います。


### 標準OBJの読み込みが復帰した時点の記録

ワーカーは標準OBJの読み込みが正常に復帰すると、形状を調べる前にジョブ直下へ `obj-load-return.json` を新規保存します。親プロセスはジョブID、ワーカーPID、読込前の指紋、実際に残ったOBJを照合します。実行結果の `standard_obj_return.status` が `recorded` なら、その読み込みの正常復帰を確認できます。復帰後の形状が別途照合できたときだけ、点・面・面角数を報告します。直後の記録が欠けても、同じ入力・PID・OBJに結び付いた戻り形状が一致すれば、独立した根拠として `matched_mesh_only` を返します。標準出力の最後の通知は `obj_checkpoint` に残ります。

記録の欠落・破損・別ジョブの記録から復帰の有無は推定できません。正常復帰と同じ呼び出しの例外記録が矛盾する場合は `conflicting_records` とし、要求4はエラーを返します。旧ジョブにはこの任意記録がありません。

### Windowsの日本語作業フォルダ

同梱Python 2.7 が起動引数のパスをWindowsのコードページで往復変換できるか確認します。表せない文字があれば、Windowsが返す同一ディレクトリの短い表記を照合して起動します。その表記でも変換できない場合は、ジョブ作成前に理由を返します。フォルダの所有者とリンクの検査では、日本語の文字を保ったまま各親フォルダをたどります。

### 同じ形状を等間隔に並べる

`copyxform` は直前の形状を指定した方向に複製する標準SOPです。入力スロット0に1本つなぎます。`count` は元の形状を含む個数（1〜64）、`translate` は隣り合うコピー間のXYZ移動量です。例えば `{"count":9,"translate":[1,0,0]}` では元の位置からX方向に1単位間隔で9個を並べます。複製後の点数で既存のジョブ上限を検査します。

### 面を押し出して厚みをつける

`polyextrude` は Houdini 17.5 の PolyExtrude 2.0（`polyextrude::2.0`）です。入力スロット0に1本つなぎ、入力の全ポリゴンを連結した成分ごとに面の法線方向へ押し出します。`distance` は押し出し量（-10〜10、既定0.25）、`inset` は前面の内側への縮小量（0〜5、既定0）、`divisions` は側面の分割数（1〜8、既定1）、`output_back` は元の面を裏面として残すか（0または1、既定0）です。グループ指定、個別要素モード、ねじれやカーブ沿いの押し出しは受け付けません。点数は入力点数×（`divisions`＋1＋`output_back`）として既存のジョブ上限で検査します。[押し出しの例](example_extrude.json)は平面を厚み0.5の板にして法線をつけます。

### 円柱・ミラー・細分化・頂点色

- `tube` は円柱・円錐台を作る生成SOPです（入力なし）。`radius` は下端と上端の半径（各0.005〜5）、`height` は高さ（0.01〜20）、`center` は中心、`rows`（2〜32）と `cols`（3〜48）は分割数、`caps` はふたの有無（0または1）です。Y軸方向の多角形メッシュに固定します。点数は `rows`×`cols` で見積もります。
- `mirror` は入力を `origin` を通り `dir` を法線とする平面で反転し、元の形状も残します。`dir` は各成分-1〜1で、ゼロベクトルは受け付けません。`consolidate` を1にすると継ぎ目の点を結合し、`tolerance`（0〜1、既定0.0001）以内の点を同じ点とみなします。`keep_original`（既定1）を0にすると反転した側だけを残します。点数は入力の2倍で見積もります。
- `subdivide` は `iterations` 回（1〜3）細分化します。`algorithm` は osdcc（OpenSubdiv Catmull-Clark、既定）/osdloop（三角形向けの Loop）/osdbilinear（形を丸めず面だけ分ける）/houdini です。`boundary` は開いた縁の点の扱い（none/edge/corner、既定 corner＝角を保つ）、`uv_interpolation` はUVなど頂点属性の補間（none/corner/corner1/corner2/sharp/bilinear、既定 corner1）で、UVの島の縁をずらしたくないときは corner や bilinear を選びます。点数は入力×4の `iterations` 乗で見積もります。
- `normal` は頂点法線を作ります。`cusp_angle`（0〜180度、既定60）より急な角は硬い辺として分け、180にすると全体をなめらかにします。`weighting` は面の重み付け uniform/angle/area（既定 angle）、`reverse` を1にすると向きを反転します。
- `color` は点属性 `Cd` に一色（各成分0〜1）を設定します。`hip_bgeo_glb` ではGLBの頂点色 COLOR_0 を元の `Cd` と照合します。

いずれも入力スロット0に1本つなぎます（`tube` を除く）。各ノードの見積もり点数は20,000以下、グラフ全体の合計は400,000以下です。

### 標準SOPカタログ（Core 17.5 と SideFX Labs 17.5）

上記の手書きSOPに加えて、`sop_catalog.py` の許可リストにある標準SOP 142種と SideFX Labs SOP 25種を `sop_graph_job` で使えます。各ノードは型・範囲つきのリテラル値と、決まったメニュー値（文字列）だけを受け付けます。グループ式・Python・式・任意パス・任意の属性名は受け付けず（グループは下記の名前付きグループだけ。VEXは使用者が承認した vex_wrangle だけ）、それ以外のHoudiniパラメータは既定値のままです。パラメータ名・メニュー値・演算子のバージョンは Houdini 17.5.460 の実物（`hou.NodeType.parmTemplates()`）から読み取り、[sop_catalog_parms_175.json](sop_catalog_parms_175.json) と照合するテストで固定しています。保存したHIPを開き直し、要求どおりの値・接続・表示ノードであることも既存のSOPと同じく検査します。

`point_generate` と `extract_centroid` は点だけ、`ends`・`carve`・`convertline` は開いた線を出すので、ジョブの最終出力にはできません（`copytopoints` や `polywire` などで面にしてから出力します）。`point_generate` は入力なしで原点に点を作ります（位置は `vex_wrangle` などで決めます）。Cap SOP はポリゴンの面ごとに蓋を作って点が最大8倍に増えるため入れていません。穴をふさぐには `polycap` を使います。`curve` も開いた線を出すので、`polywire` や `polyextrude`（`closed` 1 のとき）で面にしてから出力します。`polyspline`・`polypath` も線を出します。`hf_erode` は保存前と開き直し後の2回、指定フレームまで浸食を計算するので、最大10フレームにしています（140×140ボクセル・10フレームのジョブで約23秒）。

点数は種類ごとの控えめな見積もりで検査します（変形・属性系は入力と同数、`polybevel` は入力×2×(分割+1)×(分割+2)、`polywire` は入力×4×辺数×(分割+1)、`resample` は入力×4×`max_segments`、`boolean` は入力合計×3、`copytopoints` は入力0×入力1、`scatter` は `count`、`extrude_faces` は入力×(分割+2)、`sweep` は入力0×入力1、`ray` は入力0と同数、`voronoifracture` は (入力0＋40×入力1)×2、テスト形状は Houdini 17.5.460 で数えた固定点数、`vdb_to_mesh` は1ノード上限の20,000、`font` は1文字400点、`edgedivide` は入力×(1+3×分割)、`polybridge` は入力×(2+分割)、`polyexpand2d` は入力×(2+2×分割)、`knife` は入力×2、`starburst` は入力×3）。各ノード20,000点・全体400,000点の上限は変わりません。入力数の列が2のノードはスロット0と1の両方につなぎます。

**名前付きグループ。** `group_box`（中心と大きさの箱に入るプリミティブまたは点）、`group_normal`（法線が `dir` から `angle` 度以内のプリミティブ）、`group_every`（`every` 個ごとに `take` 個）、`group_combine`（上流の2グループの和・積・排他・差）、`group_expression`（VEXの式1つ、例 `@P.y > 0.5`、で点・プリミティブ・頂点を選ぶ）、`group_rename`（上流グループの名前を変える）、`hit_group` 1 の `ray`（当たった点）はグループを作ります。グループ名は `group_name`（英字か `_` で始まる英数字と `_`、48文字まで、ジョブ内で重複不可）を書けばその名前、省略すればノードidです。`blast`、`extrude_faces`、`smooth`、`mountain`、`peak`、`uvtransform`、`uvflatten`、`sim_cloth` の `pin_group` などのグループ欄には、そのノードより上流にあるこれらのグループノードのidを書きます（Houdini には自動でそのグループ名が入ります）。並列の枝・下流・存在しないid・グループ式（`0-3`、`@P.y>0` など）は実行前に拒否されます。`group` を省略すると入力全体が対象です。`group_expression` の式は VEX として動くので、`vex_wrangle` と同じく使用者の承認（またはサーバー起動時の自動承認設定）が必要です。`group_transfer` は入力1のグループ（`group`、入力1の上流のグループノード）を、`distance` 以内にある入力0の点・プリミティブへ同じ名前で写します。`group_delete` はグループを消し、`group_rename` は名前を変えます。そのあとのノードが元のグループを読むことは拒否されます（名前を変えたグループは `group_rename` のidで参照します）。`test_squab` は medium/hard が1ノード20,000点を超えるため easy だけです。

**属性とパック。** 属性名は種類ごとの決まった候補だけです（`attribblur` は Cd/P/N、`attribtransfer` は Cd/N/Alpha、`attribpromote` は Cd/Alpha/pscale、`enumerate` は index/id、`cluster` は cluster）。`pack` の出力はパック済みプリミティブで、`unpack` 以外のSOPにはつなげず、ジョブの出力にもできません。`explodedview` は `name` 属性で部品を分けるので、`assemble` や `voronoifracture` の後ろで使います。

**文字。** `font` の `text` は英数字、空白、`. , ! ? : ; ( ) + = * / _ -` だけの1〜32文字です。Houdini が文字列の中で展開する `$`、バッククォート、バックスラッシュ、引用符は受け付けません。フォントは Houdini 既定の書体のままです。`polybridge` の `source` と `target` には、上流にある別々の `group_box`/`group_normal` のidを指定します。

**VDBボリューム（SDF）。** `vdb_from_mesh` でポリゴンを符号付き距離場（SDF）のVDBにし、`vdb_combine`（和・積・差）、`vdb_smooth_sdf`、`vdb_reshape_sdf`（膨張・収縮・オープン・クローズ）で加工し、`vdb_to_mesh` でポリゴンに戻します。ボリュームはこの5種の間だけを流れ、ポリゴン用SOPにつなぐ、ボリュームのまま出力する、といったグラフは実行前に拒否されます。`vdb_from_mesh` は入力の最も長い辺が `voxel_size` の100倍を超えると、ボリュームを作る前にワーカーが止めます（ジョブは失敗し、理由は worker-io に残ります）。`vdb_to_mesh` の結果が20,000点を超える場合も失敗するので、`adaptivity` を上げるか `polyreduce` を後ろにつなぎます。フォグボリューム、雲、流体、VEXによるボリューム編集は対象外です。

| 種類 | Houdini 17.5 の演算子 | 入力数 | パラメータ（範囲またはメニュー値） |
|---|---|---|---|
| `assemble` | `assemble` | 1 | — |
| `attribblur` | `attribblur` | 1 | `attribute` Cd/P/N, `group` group_box/group_normal の id（省略で全体）, `iterations` 1〜100, `mode` laplacian/volpreserving |
| `attribcopy` | `attribcopy` | 2 | `attribute` Cd/uv/N/P, `class` points/prims/vertices, `new_name` ''（同じ名前）/prevpos/rest（入力1の属性をその名前で入力0に写す。`detangle` 用の前の位置は `attribute` P と `new_name` prevpos） |
| `attribcreate` | `attribcreate::2.0` | 1 | `name`（小文字で始まる新しい名前。既にある属性は上書きせずエラー）, `class` detail/primitive/point/vertex, `type` float/int, `size` 1〜3, `value` -1000〜1000 |
| `attribdelete` | `attribdelete` | 1 | `point`・`primitive`・`vertex`・`detail` それぞれ空白区切りの属性名（最大8つ、ワイルドカードなし、`P` は消せない） |
| `attribnoise` | `attribnoise` | 1 | `amplitude` 0〜10, `attribute` Cd/P, `element_size` 0.01〜100, `offset` -100〜100 |
| `attribpromote` | `attribpromote` | 1 | `attribute` Cd/Alpha/pscale, `from` point/primitive/vertex/detail, `method` max/min/mean/median/sum/first/last, `to` point/primitive/vertex/detail |
| `attribrandomize` | `attribrandomize` | 1 | `max` 0〜1, `min` 0〜1, `seed` 0〜9999 |
| `attribtransfer` | `attribtransfer` | 2 | `attribute` Cd/N/Alpha, `blend` 0〜100, `radius` 0.001〜100 |
| `bend` | `bend` | 1 | `angle` -360〜360, `capture_dir` -1〜1, `capture_length` 0.01〜100, `capture_origin` -50〜50, `taper` 0〜10, `twist` -360〜360 |
| `blast` | `blast` | 1 | `group` group_box/group_normal の id（必須）, `keep_selected` 0〜1 |
| `boolean` | `boolean::2.0` | 2 | `operation` union/intersect/subtract |
| `boolean_fracture` | `booleanfracture` | 2 | `detriangulate` none/unchanged/all |
| `bound` | `bound` | 1 | `oriented` 0〜1, `padding` 0〜10 |
| `bulge` | `bulge` | 2 | `magnitude` -10〜10 |
| `carve` | `carve` | 1 | `first` 0〜1, `second` 0〜1 |
| `circle` | `circle` | 0 | `center` -50〜50, `divisions` 3〜512, `orient` xy/yz/zx, `radius` 0.005〜50 |
| `clean` | `clean` | 1 | `delete_unused_points` 0〜1, `fuse_points` 0〜1 |
| `clip` | `clip` | 1 | `dir` -1〜1, `distance` -50〜50, `keep` above/below/both, `origin` -50〜50 |
| `cluster` | `cluster` | 1 | `clusters` 1〜256, `iterations` 1〜200, `seed` 0〜9999 |
| `connectivity` | `connectivity` | 1 | `by` point/prim |
| `convertline` | `convertline` | 1 | — |
| `convex_decomposition` | `convexdecomposition` | 1 | `max_concavity` 0.001〜10, `solid` 0〜1 |
| `copytopoints` | `copytopoints` | 2 | `pack` 0〜1 |
| `curve` | `curve` | 0 | `points` "x,y,z x,y,z ..." の文字列または `[[x,y,z], ...]` の数値配列（2〜32点、各成分は小数点以下6桁まで、±999 m 以内）, `unit` m/cm/mm（既定 m、メートルへ厳密に換算）, `closed` 0〜1 |
| `deltamush` | `deltamush` | 1 | `iterations` 1〜100, `pin_border` 0〜1, `step` 0〜1, `method` uniform/edgelength（辺の長さで重み付け）, `recompute_normals` 0〜1（既定1） |
| `detangle` | `detangle` | 1 | 点属性 `prevpos`（衝突していない前の位置）からの動きを見て、めり込みや自己交差を押し戻します（Vellum の後処理と同じノード）。`prevpos` は `attribcopy`（`attribute` P、`new_name` prevpos、入力1に変形前の形）で用意します。属性がないと Houdini は何もせずに形を通してしまうため、入力0の上流に `new_name` prevpos の `attribcopy` がないジョブは実行前に拒否します。`thickness` 0.001〜1（既定0.05）, `self_collisions` 0〜1（既定1）, `cap_displacement` 0〜1 と `max_displacement` 0〜10（1点の移動量の上限）, `resolve_all` 0〜1 と `resolve_all_passes` 1〜10, `self_friction`・`external_friction` 0〜1 |
| `detangle_collider` | `detangle` | 2 | `detangle` と同じで、入力1を動かない衝突物（体など）として使います。入力1の点数は数えず入力0と同数で見積もります |
| `dissolve` | `dissolve::2.0` | 1 | `group` group_box/group_normal の id（必須） |
| `edge_flip` | `edgeflip` | 1 | `cycles` 1〜10（三角形どうしの共有エッジを回す。先に triangulate） |
| `edgecusp` | `edgecusp` | 1 | — |
| `edgedivide` | `edgedivide` | 1 | `divisions` 2〜8 |
| `ends` | `ends` | 1 | `close` open/closesharp/closeround/unroll/unrollshared |
| `enumerate` | `enumerate` | 1 | `attribute` index/id, `element` point/primitive |
| `explodedview` | `explodedview::2.0` | 1 | `scale` 1〜10 |
| `extract_centroid` | `extractcentroid` | 1 | `method` com/bbox, `per` pieces/detail |
| `extrude_faces` | `polyextrude::2.0` | 1 | `distance` -10〜10, `divisions` 1〜8, `group` group_box/group_normal の id（必須）, `inset` 0〜5, `mode` components/elements |
| `facet` | `facet` | 1 | `post_normals` 0〜1, `unique_points` 0〜1 |
| `font` | `font` | 0 | `align` left/center/right, `center` -50〜50, `size` 0.01〜20, `text` 英数字と . , ! ? : ; ( ) + = * / _ - と空白、1〜32文字 |
| `fractal` | `fractal` | 1 | `direction` -1〜1, `divisions` 1〜4, `fixed_boundary` 0〜1, `scale` 0〜10, `seed` 0〜9999, `smooth` 0〜1 |
| `fracture_points` | `voronoifracturepoints` | 1 | `count` 1〜200, `seed` 0〜9999 |
| `fuse` | `fuse::2.0` | 1 | `distance` 0〜10 |
| `group_box` | `groupcreate` | 1 | `center` -50〜50, `element` primitive/point, `partial` 0〜1, `size` 0.001〜100, `group_name`（省略でid） |
| `group_combine` | `groupcombine` | 1 | `a` group_box/group_normal の id（必須）, `b` group_box/group_normal の id（必須）, `operation` or/and/xor/sub, `group_name`（省略でid） |
| `group_delete` | `groupdelete` | 1 | `group` 上流のグループノードの id（必須） |
| `group_every` | `grouprange` | 1 | `group_name`（省略でid）, `element` prims/points, `every` 2〜100, `offset` 0〜99, `take` 1〜99 |
| `group_expression` | `groupexpression` | 1 | `code` VEXの式（使用者の承認が必要）, `element` point/primitive/vertex, `group_name`（省略でid） |
| `group_rename` | `grouprename` | 1 | `group` 上流のグループノードの id（必須）, `group_name` 新しい名前（省略でid） |
| `group_transfer` | `grouptransfer` | 2 | `group` 入力1の上流のグループノードの id（必須）, `distance` 0.0001〜100 |
| `group_normal` | `groupcreate` | 1 | `angle` 0〜180, `dir` -1〜1, `group_name`（省略でid） |
| `hf_blur` | `heightfield_blur` | 1 | `iterations` 1〜50, `method` blur/boxblur/expand/shrink, `radius` 0〜50 |
| `hf_clip` | `heightfield_clip` | 1 | `clip_max` 0〜1, `clip_min` 0〜1, `max_height` -100〜100, `min_height` -100〜100, `soft` 0〜1 |
| `hf_create` | `heightfield` | 0 | `center` -50〜50, `grid_spacing` 0.02〜10, `initial_height` -50〜50, `size` 1〜200 |
| `hf_distort` | `heightfield_distort` | 1 | `amplitude` 0〜50, `element_size` 0.01〜200, `noise` simplex/curl, `octaves` 1〜10, `roughness` 0〜1, `steps` 1〜10 |
| `hf_erode` | `heightfield_erode::2.0` | 1 | `frames` 1〜10, `global_rate` 0〜10, `hydro_rate` 0〜1, `rain` 0〜2, `thermal_rate` 0〜1 |
| `hf_erode_thermal` | `heightfield_erode_thermal` | 1 | `cut_angle` 0〜90, `erosion_rate` 0〜1, `global_rate` 0〜20, `iterations` 1〜200, `seed` 0〜1000 |
| `hf_layer` | `heightfield_layer` | 2 | `blend` 0〜1, `mode` replace/add/subtract/diff/multiply/max/min/blend |
| `hf_mask_feature` | `heightfield_maskbyfeature` | 1 | `by_height` 0〜1, `by_slope` 0〜1, `combine` replace/add/subtract/multiply/max/min, `invert` 0〜1, `max_height` -100〜100, `max_slope` 0〜90, `min_height` -100〜100, `min_slope` 0〜90 |
| `hf_mask_occlusion` | `heightfield_maskbyocclusion` | 1 | `combine` replace/add/subtract/multiply/max/min, `searches` 4〜64, `view_distance` 0.1〜200 |
| `hf_noise` | `heightfield_noise` | 1 | `amplitude` -50〜50, `basis` perlin/simplex/sparse/worleyFA/alligator, `combine` replace/add/subtract/multiply/max/min, `element_size` 0.01〜200, `fractal` none/fBm/mfT/hmfT, `octaves` 1〜10, `offset` -50〜50, `roughness` 0〜1 |
| `hf_pattern` | `heightfield_pattern` | 1 | `combine` replace/add/subtract/multiply/max/min, `height` -50〜50, `offset` -100〜100, `pattern` ramp/expramp/steps/stripes/stars/cells, `rotate` -360〜360, `size` 0.01〜200 |
| `hf_project` | `heightfield_project` | 2 | `combine` replace/add/multiply/max/min, `farthest` 0〜1, `max_distance` 0.1〜1000 |
| `hf_remap` | `heightfield_remap` | 1 | `clamp` 0〜1, `input_max` -100〜100, `input_min` -100〜100, `output_max` -100〜100, `output_min` -100〜100 |
| `hf_resample` | `heightfield_resample` | 1 | `scale` 0.25〜2 |
| `hf_slump` | `heightfield_slump` | 1 | `iterations` 1〜200, `mode` smooth/granular, `repose_angle` 0〜90, `spread_rate` 0〜10 |
| `hf_terrace` | `heightfield_terrace` | 1 | `max_height` -50〜50, `min_height` -50〜50, `offset` -50〜50, `smooth_edges` 0〜50, `step_size` 0.01〜50 |
| `hf_crop` | `heightfield_crop` | 1 | `size` [x, z] 0.1〜400, `center`（その範囲だけ残す） |
| `hf_cutout_by_object` | `heightfield_cutoutbyobject` | 2 | `combine` replace/intersect/union/subtract, `invert` 0〜1, `crop` 0〜1（入力1のポリゴンの真下の部分で切り抜く） |
| `hf_flow_field` | `heightfield_flowfield` | 1 | `iterations` 1〜500, `rain_amount` 0〜10, `rain_density` 0〜1, `seed`（水の流れを flow レイヤーと mask に書く） |
| `hf_mask_by_object` | `heightfield_maskbyobject` | 2 | `method` ray/volume/sdf, `blur_radius` 0〜100, `combine` replace/add/subtract/diff/multiply, `invert` 0〜1（入力1のポリゴンの下を mask にする） |
| `hf_scatter` | `heightfield_scatter::2.0` | 1 | `count` 1〜20000, `seed`, `relax` 0〜1（mask の濃いところに点をばらまく。点だけなので Copy to Points につなぐ） |
| `hf_to_mesh` | `convertheightfield` | 1 | `lod` 0.05〜1, `surface` quads/triangles/alttriangles |
| `hf_xform` | `heightfield_xform` | 1 | `height_offset` -50〜50, `height_scale` -10〜10, `rotate` -360〜360, `translate` -100〜100 |
| `hole` | `hole` | 1 | `angle` 0〜180, `distance` 0〜10 |
| `knife` | `knife` | 1 | `dir` -1〜1, `keep` above/below/both, `origin` -50〜50 |
| `labs_align_distribute` | `gamedev::sop_align_and_distribute` | 1 | `sort_by` 0/1/2, `offset` 0〜10, `axis` 0/1/2, `alignment` 0/1/2（つながった部品ごとに並べる） |
| `labs_axis_align` | `gamedev::sop_axis_align` | 1 | `unit_size` 0〜1, `x` 0/1/2/3, `y` 0/1/2/3, `z` 0/1/2/3 |
| `labs_box_clip` | `gamedev::sop_box_clip` | 1 | `size` 0.01〜100, `center` -50〜50, `cap` 0〜1 |
| `labs_calculate_slope` | `gamedev::sop_calculate_slope` | 1 | — |
| `labs_color_gradient` | `gamedev::sop_color_gradient` | 1 | `axis` 0/1/2/3, `rotation` 0〜360 |
| `labs_delete_small_parts` | `gamedev::sop_delete_small_parts` | 1 | `mode` perimeter/area, `threshold` 0〜1000 |
| `labs_disc` | `gamedev::sop_disc_generator` | 0 | `arc_end` 1〜360, `inner_radius` 0〜50, `outer_radius` 0.01〜50, `u_segments` 3〜128, `v_segments` 1〜64 |
| `labs_dissolve_flat_edges` | `gamedev::sop_dissolve_flat_edges` | 1 | `max_angle` 0〜90 |
| `labs_distance_from_border` | `gamedev::sop_distance_from_border` | 1 | `metric` edge/global/surface, `reverse` 0〜1, `as_color` 0〜1 |
| `labs_edge_color` | `gamedev::sop_edge_color` | 1 | `color` 0〜1 |
| `labs_extract_borders` | `gamedev::sop_extract_borders` | 1 | `uv_borders` 0〜1（境界を線で出す） |
| `labs_extract_silhouette` | `gamedev::sop_extract_silhouette::1.0` | 1 | `axis` 0/1/2（輪郭を線で出す） |
| `labs_mesh_slice` | `gamedev::sop_mesh_slice` | 1 | `divisions` 1〜4, `cap` 0〜1 |
| `labs_multi_bbox` | `gamedev::multi_bounding_box` | 1 | `divisions` 1〜4 |
| `labs_occlusion` | `gamedev::sop_calculate_occlusion::2.0` | 1 | `rays` 1〜100, `max_distance` 0.01〜100, `as_color` 0〜1 |
| `labs_quadrangulate` | `gamedev::sop_quadrangulate::2.0` | 1 | `normal_angle` 0〜180 |
| `labs_remove_inside_faces` | `gamedev::sop_remove_inside_faces` | 1 | `precision` 0.001〜0.05 |
| `labs_soften_normals` | `gamedev::sop_soften_normals` | 1 | `cusp_angle` 0〜180 |
| `labs_sphere` | `gamedev::sphere_generator` | 0 | `scale` 0.005〜20, `subdivisions` 0〜5 |
| `labs_spiral` | `gamedev::sop_spiral` | 0 | `radius` 0.01〜50, `height` 0〜50, `loops` 0.1〜50, `points` 2〜500, `helix_count` 1〜10（線を出す） |
| `labs_symmetrize` | `gamedev::sop_symmetrize` | 1 | `dir` -1〜1, `origin` -50〜50 |
| `labs_thicken` | `gamedev::sop_thicken` | 1 | `both_directions` 0〜1, `depth` -5〜5 |
| `labs_uv_transfer` | `gamedev::sop_uv_transfer` | 2 | `tolerance` 0〜10（2つ目の入力の uv を1つ目に移す） |
| `labs_uv_unitize` | `gamedev::sop_uv_unitize` | 1 | — |
| `labs_voxel_mesh` | `gamedev::sop_voxelmesh` | 1 | `resolution` 0.02〜10, `smooth_iterations` 0〜10, `max_points` 1〜20000（点数の上限） |
| `line` | `line` | 0 | `dir` -1〜1, `length` 0.01〜100, `origin` -50〜50, `points` 2〜1024 |
| `magnet` | `magnet` | 2 | `scale` 0.01〜10, `translate` -10〜10 |
| `matchaxis` | `matchaxis` | 1 | `from` -1〜1, `to` -1〜1 |
| `matchsize` | `matchsize` | 1 | `center` -50〜50, `justify_y` none/min/center/max, `scale_to_size` 0〜1, `size` 0.005〜100 |
| `measure` | `measure::2.0` | 1 | `measure` perimeter/area |
| `mountain` | `mountain::2.0` | 1 | `element_size` 0.01〜100, `group` group_box/group_normal の id（省略で全体）, `height` -10〜10, `offset` -100〜100 |
| `name` | `name` | 1 | `name` 名前の文字列, `class` primitive/point |
| `nurbs_grid` | `grid` | 0 | `size`, `center`, `rows`・`cols` 4〜64（NURBS の平面。nurbs_* のあとは nurbs_to_mesh でポリゴンにする） |
| `nurbs_refine` | `refine` | 1 | `count` 1〜8（NURBS 面の U・V に isoparm を足す） |
| `nurbs_sphere` | `sphere` | 0 | `radius`, `center`, `rows`・`cols` 4〜64（NURBS の球） |
| `nurbs_to_mesh` | `convert` | 1 | `lod` 0.05〜2（NURBS 面をポリゴンにする。点数の見積もりは CV 数 ×(1+11×lod)²） |
| `nurbs_tube` | `tube` | 0 | `radius` 上下2つ, `height`, `center`, `rows`・`cols` 4〜64（ふたのない NURBS のチューブ） |
| `tet_surface` | `tetrasurface` | 1 | なし（四面体メッシュの外側の三角形をポリゴンで返す） |
| `tetrahedralize` | `tetrahedralize::2.0` | 1 | `quality` 0〜1, `radius_edge` 1.05〜4, `min_dihedral` 0〜18, `max_steiner` 0〜5000（ポリゴンを四面体メッシュにする。tet_surface でポリゴンに戻す。点数の見積もりは入力×2＋max_steiner） |
| `null` | `null` | 1 | — |
| `pack` | `pack` | 1 | `by_name` 0〜1, `pivot` origin/centroid |
| `peak` | `peak` | 1 | `distance` -10〜10, `group` group_box/group_normal の id（省略で全体） |
| `planar_patch` | `planarpatch` | 0 | `center` -50〜50, `edge_length` 0.02〜10, `plane` xy/yz/zx, `shape` rectangle/trapezoid/circle/ring, `size` 0.1〜50 |
| `platonic` | `platonic` | 0 | `center` -50〜50, `radius` 0.005〜20, `solid` cube/dodecahedron/icosahedron/octahedron/soccerball/tetrahedron |
| `point_generate` | `pointgenerate` | 0 | `count` 1〜20000, `seed` 0〜1000 |
| `pointjitter` | `pointjitter` | 1 | `axis_scale` 0〜1, `scale` 0〜10, `seed` 0〜9999 |
| `polybevel` | `polybevel::2.0` | 1 | `divisions` 1〜6, `offset` 0〜5, `shape` solid/crease/chamfer/round |
| `polybridge` | `polybridge` | 1 | `curved` 0〜1, `divisions` 1〜32, `source` group_box/group_normal の id（必須）, `target` group_box/group_normal の id（必須） |
| `polycap` | `polycap` | 1 | `reverse` 0〜1, `triangulate` 0〜1 |
| `polydoctor` | `polydoctor` | 1 | `passes` 1〜50 |
| `polyexpand2d` | `polyexpand2d` | 1 | `divisions` 1〜8, `offset` 0.001〜10, `output` curves/surfaces |
| `polyfill` | `polyfill` | 1 | `mode` none/tris/trifan/quadfan/quads |
| `polyframe` | `polyframe` | 1 | `entity` primitive/point, `orthogonal` 0〜1, `style` edge1/edge2/primC/texuv |
| `polyloft` | `polyloft` | 1 | `close_u` 0〜1, `close_v` 0〜1 |
| `polypath` | `polypath` | 1 | `close_loops` 0〜1, `max_gap` 0〜10 |
| `polyreduce` | `polyreduce::2.0` | 1 | `target` poly_percent（面の割合）/pt_percent（点の割合）/poly_count（面の数）/pt_count（点の数）、`percentage` 1〜100（割合のとき）、`count` 4〜20000（数のとき）、`keep_reducing` 0/1 と `tolerance` 0〜1（形が許容差に収まる間は目標を越えて減らす）、`original_points` 0/1（元の点の位置だけを使う）、`preserve_quads` 0/1（四角形だけの入力を四角形のまま減らす）、`equalize_lengths` 0〜1、`boundary_weight` 0.1〜100（開いた縁を守る強さ）、`seam_weight` 0.1〜100（UVなど頂点属性の継ぎ目を守る強さ）、`seam_attributes` all（N以外の全頂点属性）/uv |
| `polyspline` | `polyspline` | 1 | `basis` bezier/sbezier/c1bezier/degree2/bspline/cardinal/linear, `divisions` 1〜32, `tension` 0〜2 |
| `polywire` | `polywire` | 1 | `radius` 0.0005〜5, `segments` 1〜8, `sides` 3〜16 |
| `prim_transform` | `primitive` | 1 | `rotate` -360〜360, `scale` 0.01〜100, `translate` -50〜50 |
| `ray` | `ray` | 2 | `method` minimum/project, `dir` -1〜1, `dir_from` vector/normal（normal は入力0の N）, `lift` -10〜10, `scale` 0〜1, `bias` 0〜10, `max_distance` 0〜100（0で無制限）, `reverse_rays` 0〜1, `group` 上流の点グループノードの id（省略で全体）, `put_distance`（dist）・`put_normal`（N）・`put_hit_prim`（hitprim）・`put_hit_uv`（hitprimuv） 0〜1, `hit_group` 0〜1（当たった点のグループ、名前は `group_name`、省略でid） |
| `rbd_fracture` | `rbdmaterialfracture::2.0` | 1 | `pieces` 2〜30, `seed` 0〜1000 |
| `relax` | `relax` | 1 | `group` group_box/group_normal の id（省略で全体）, `iterations` 1〜100, `radius` 0.001〜100 |
| `remesh` | `remesh` | 1 | `target_edge` 0.01〜10, `iterations` 1〜10, `smoothing` 0〜1, `max_points` 1〜20000（点数の上限。超えるとジョブが止まる） |
| `resample` | `resample` | 1 | `max_segments` 1〜256, `segment_length` 0.001〜100 |
| `rest` | `rest` | 1 | — |
| `reverse` | `reverse` | 1 | — |
| `revolve` | `revolve` | 1 | `arc` closed/openarc, `dir` -1〜1, `divisions` 3〜128, `origin` -50〜50, `sweep` 1〜360 |
| `ripple` | `ripple::2.0` | 1 | `center` -50〜50, `decay` 0〜10, `height` -10〜10, `ripples` 1〜16, `seed` 0〜9999, `size` 0.01〜100, `wavelength` 0.01〜100 |
| `scatter` | `scatter::2.0` | 1 | `count` 1〜4096, `relax` 0〜1, `seed` 0〜9999 |
| `shape_blend` | `sblend::2.0` | 2 | `blend` 0〜1 |
| `shrinkwrap` | `shrinkwrap::2.0` | 1 | `shrink` 0〜10 |
| `skin` | `skin` | 1 | `close` nonewv/wv |
| `smooth` | `smooth::2.0` | 1 | `filter_quality` 1〜5, `group` group_box/group_normal の id（省略で全体）, `method` uniform/scaledominant/curvaturedominant, `strength` 0〜100 |
| `soft_peak` | `softpeak` | 1 | `group` group_* の id（必須）, `distance` -100〜100, `radius` 0.001〜1000, `falloff` linear/quadratic/cubic/meta, `metric` edges/global/surface（グループを法線方向に柔らかく押し出す。上流に normal が必要） |
| `softxform` | `softxform` | 1 | `falloff` linear/quadratic/cubic/meta, `group` group_box/group_normal の id（必須）, `radius` 0.001〜100, `rotate` -360〜360, `scale` 0.01〜100, `translate` -50〜50 |
| `sort` | `sort` | 1 | `points` none/byx/byy/byz/rev/seed, `prims` none/byx/byy/byz/rev/seed, `seed` 0〜9999 |
| `starburst` | `starburst` | 1 | `distance` -10〜10, `group` group_box/group_normal の id（省略で全体）, `inset` 0〜1 |
| `superquad` | `superquad` | 0 | `center` -50〜50, `cols` 3〜64, `exp_xy` 0.05〜10, `exp_z` 0.05〜10, `radius` 0.005〜20, `rows` 3〜64 |
| `sweep` | `sweep` | 2 | `roll` -360〜360, `scale` 0.01〜100, `skin` off/on/auto, `twist` -3600〜3600 |
| `switch` | `switch` | 2 | `input` 0〜1 |
| `test_pighead` | `testgeometry_pighead` | 0 | `difficulty` easy/medium/hard, `scale` 0.01〜20, `t` -50〜50 |
| `test_rubbertoy` | `testgeometry_rubbertoy` | 0 | `scale` 0.01〜20, `t` -50〜50 |
| `test_shaderball` | `testgeometry_shaderball` | 0 | `pedestal` 0〜1, `scale` 0.01〜20, `t` -50〜50 |
| `test_squab` | `testgeometry_squab` | 0 | `difficulty` easy, `scale` 0.01〜20, `t` -50〜50 |
| `timeshift` | `timeshift` | 1 | `frame` 1〜240 |
| `torus` | `torus` | 0 | `center` -50〜50, `cols` 3〜64, `radius` 0.005〜20, `rows` 3〜64 |
| `triangulate` | `divide` | 1 | — |
| `triangulate2d` | `triangulate2d::3.0` | 1 | — |
| `tridivide` | `tridivide` | 1 | `iterations` 0〜4 |
| `twist` | `twist` | 1 | `axis` x/y/z, `operation` twist/bend/shear/taper/ltaper/squash, `pivot` -50〜50, `strength` -720〜720 |
| `unpack` | `unpack` | 1 | — |
| `uv_autoseam` | `uvautoseam` | 1 | `merge_threshold` 0〜1 |
| `uv_fuse` | `uvfuse` | 1 | `distance` 0〜1 |
| `uv_project` | `uvproject` | 1 | `projection` planar/spherical/cylindrical, `rotate` -360〜360, `scale` 0.001〜100, `translate` -50〜50 |
| `uvflatten` | `uvflatten::3.0` | 1 | `group` group_box/group_normal の id（省略で全体）, `method` scp/abf, `seams` group_box/group_normal の id（省略で全体） |
| `uvlayout` | `uvlayout::3.0` | 1 | `padding` 0〜64, `rotations` none/PI/PI2/PI4/PI8 |
| `uvtransform` | `uvtransform::2.0` | 1 | `group` group_box/group_normal の id（省略で全体）, `rotate` -360〜360, `scale` 0.01〜100, `translate` -10〜10 |
| `vdb_combine` | `vdbcombine` | 2 | `operation` sdfunion/sdfintersect/sdfdifference |
| `vdb_from_mesh` | `vdbfrompolygons` | 1 | `band_voxels` 1〜6, `fill_interior` 0〜1, `voxel_size` 0.01〜10 |
| `vdb_from_particles` | `vdbfromparticles` | 1 | `voxel_size` 0.01〜10, `radius_scale` 0.01〜100（点を球とみなして SDF にする。ボクセル数の上限は vdb_from_mesh と同じ） |
| `vdb_reshape_sdf` | `vdbreshapesdf` | 1 | `operation` dilate/erode/open/close, `voxel_offset` 0〜10 |
| `vdb_smooth_sdf` | `vdbsmoothsdf` | 1 | `iterations` 1〜10, `operation` meanvalue/gaussian/medianvalue/meancurvature/laplacianflow, `radius` 1〜5 |
| `vdb_activate_sdf` | `vdbactivatesdf` | 1 | `half_width` 1〜10（SDF の帯を広げる） |
| `vdb_coarsen` | `vdbresample` | 1 | `voxel_scale` 1〜10（ボクセルを粗くするだけ）, `order` point/linear/quadratic |
| `vdb_morph_sdf` | `vdbmorphsdf` | 2 | `time_step` 0〜10, `renormalize_steps` 1〜10（入力0の SDF を入力1の形へ近づける） |
| `vdb_renormalize_sdf` | `vdbrenormalizesdf` | 1 | `iterations` 1〜20, `accuracy` first/second/weno |
| `vdb_segment` | `vdbsegmentbyconnectivity` | 1 | なし（つながっていない塊ごとに別の VDB に分ける） |
| `vdb_smooth` | `vdbsmooth` | 1 | `operation` mean/gauss/median, `radius` 1〜5, `iterations` 1〜10 |
| `vdb_to_mesh` | `convertvdb` | 1 | `adaptivity` 0〜1, `isovalue` -5〜5 |
| `vdb_to_spheres` | `vdbtospheres` | 1 | `max_spheres` 1〜2000, `min_radius` 0〜50（ボクセル単位）, `overlapping` 0〜1（球を pscale つきの点で出す。Copy to Points につなぐ） |
| `vertex_split` | `vertexsplit` | 1 | `attribute` uv/N, `tolerance` 0〜1 |
| `vex_wrangle` | `attribwrangle` | 1 | `code` VEX（最大4000文字、使用者の承認が必要）, `max_points` 1〜20000, `run_over` point/primitive/vertex/detail |
| `vex_wrangle2` | `attribwrangle` | 2 | `code` VEX（最大4000文字、使用者の承認が必要）, `max_points` 1〜20000, `run_over` point/primitive/vertex/detail |
| `voronoifracture` | `voronoifracture::2.0` | 2 | `inside_faces` 0〜1 |
| `cluster_points` | `clusterpoints` | 1 | `clusters` 1〜500, `iterations` 1〜200, `seed` 0〜9999, `as_color` 0〜1（点に cluster 属性、色分け） |
| `crease` | `crease` | 1 | `weight` 0〜10（全エッジに creaseweight をつける。Subdivide で効く） |
| `delete_bounds` | `delete` | 1 | `entity` primitive/point, `size`・`center`（箱の範囲）, `mode` delete/keep（箱の中を消す・残す） |
| `point_deform` | `pointdeform` | 3 | `radius` 0.001〜100, `min_points` 1〜64, `max_points` 1〜200（入力0の形を、入力1の点から入力2の点への動きで変形） |
| `point_replicate` | `pointreplicate` | 1 | `per_point` 1〜100, `shape` box/sphere/cylinder/cone/grid/circle, `size`, `seed`（各点のまわりに点をばらまく。点だけなので Copy to Points などにつなぐ） |
| `poly_stitch` | `polystitch` | 1 | `tolerance` 0〜1 |
| `intersection_stitch` | `intersectionstitch` | 2 | `tolerance` 0〜1（2つの入力を交線で切ってつなぎ、1つの三角形メッシュにする） |
| `shortest_path` | `findshortestpath` | 1 | `start`・`end` 点番号（最短経路の線。線なので PolyWire などにつなぐ） |
| `trail_velocity` | `trail` | 1 | `scale` 0〜100, `method` backward/central/forward（動きから速度 v を計算） |
| `attrib_from_volume` | `attribfromvolume` | 2 | `attribute` dist/Cd（入力0の点に、入力1の SDF の値を書く） |
| `cloud` | `cloud` | 1 | `voxel_size` 0.01〜10, `density` 0.1〜100, `smoothing` 0〜10（ポリゴンから雲の density ボリュームを作る。vdb_from_mesh と同じボクセル数の上限。vdb_to_mesh の isovalue を少し正の値にすると形になる） |
| `cloud_noise` | `cloudnoise` | 1 | `amount` 0〜2, `element_size` 0.01〜10, `octaves` 1〜8, `offset`, `advect` 0〜2（雲の density をノイズで削る。時間は0で固定） |
| `connect_points` | `connectadjacentpieces` | 1 | `radius` 0.001〜100, `max_connections` 1〜10（近い点どうしを線でつなぐ。線なので PolyWire につなぐ） |
| `graph_color` | `graphcolor` | 1 | `element` prim/point（隣どうしが違う番号になる color 属性） |
| `point_velocity` | `pointvelocity` | 1 | `velocity`, `curl_noise` 0〜1, `curl_scale` 0〜100, `swirl_size` 0.01〜100, `turbulence` 1〜8（点に速度 v をつける） |
| `points_from_volume` | `pointsfromvolume` | 1 | `separation` 0.01〜10, `jitter` 0〜1, `seed`, `max_points` 1〜20000（SDF の中を点で埋める。超えたら止まる） |
| `blend_shape` | `blendshapes::2.0` | 2 | `weight` -2〜2（入力0の形を、同じ点数の入力1の形へ混ぜる。1で入力1の形） |
| `falloff` | `falloff` | 1 | `group` group_* の id（必須）, `radius` 0.001〜1000, `metric` edge/global/surface, `reverse` 0〜1（グループからの距離を 0〜1 の falloff 属性に） |
| `group_promote` | `grouppromote` | 1 | `group` group_* の id（必須）, `to` points/prims, `only_full` 0〜1（同じ名前のまま点／面のグループに変える） |
| `loop_begin` | `block_begin` | 1 | `end` 対応する loop_end の id（必須）, `mode` piece/feedback。For-Each ループの入口 |
| `loop_end` | `block_end` | 1 | `begin` 対応する loop_begin の id（必須）, `mode` piece/feedback（loop_begin と同じ）, `iterations` 1〜50（feedback の回数）。piece は上流の connectivity（by prim）でつながったピースごとに中身を実行してまとめ、feedback は中身を自分の結果に繰り返し適用する。中身はループの中だけを読み書きし、点数が入力に比例するノード（feedback は入力1つで点数を変えないノード）に限る。入れ子は不可 |
| `meta_merge` | `merge` | 2 | なし（メタボールどうしをまとめる。まとめたものは影響し合う） |
| `meta_to_mesh` | `convertmeta` | 1 | `lod` 0.1〜4（メタボールをポリゴンにする） |
| `metaball` | `metaball` | 0 | `radius`, `center`, `weight` -10〜10（既定2。負の値は形をへこませる）。metaball・meta_merge のあとは meta_to_mesh でポリゴンにする |
| `windingnumber` | `windingnumber` | 2 | `mode` xyz/xy/yz/zx, `solid_angle` 0〜1（1つ目の入力の点に、2つ目のメッシュの winding_number 属性をつける） |
| `xformaxis` | `xformaxis` | 1 | `dir` -1〜1, `origin` -50〜50, `rotate` -360〜360, `scale` 0.01〜100, `translate` -50〜50 |

`labs_` で始まる種類は SideFX Labs for Houdini 17.5（旧 Game Development Toolset、リリース 1.232 の `SideFX_GameDevelopmentToolset.hda`）のSOPです。サーバーを起動する環境変数 `BOUNDED_MCP_LABS_HDA` にそのHDAの絶対パスを設定したときだけ使えます。ワーカーはジョブごとにファイルを作業フォルダへ複製しながら SHA-256 を照合し、固定したリリースと一致した複製だけをインストールします。設定がない場合や別の版の場合、`labs_` を含むジョブは実行前に拒否されます。保存したHIPを別のHoudiniで開くときも Labs 17.5 が必要です。Labs のうち外部ツール・ファイル入出力・Python処理を伴うノード（写真測量、ベイク、エクスポートなど）は対象外です。追加する Labs SOP は、HDA 調査機能（`hda_library.inspect_definition`）で中身を調べ、Python 式・Python ノード・シェル・ファイルの読み書きを含まないものだけを選んでいます（Labs の OnCreated はノードの色を変えるだけで、ジョブでは実行しません）。

### Mantra で1枚レンダーする（render）

`sop_graph_job` に任意の `render` を付けると、ジョブの出力ジオメトリを Mantra で1枚レンダーし、`artifacts/render.png` に保存します。どの `delivery` とも組み合わせられます。指定できるのは次の数値と選択肢だけで、ファイルパス・シェーダー・任意のレンダー設定は受け付けません。

- `camera`：`position`・`look_at`（各 -200〜200）、`focal`（10〜200 mm、既定50）、`projection`（`perspective` 既定・`ortho`）、`ortho_width`（平行投影の幅、0.1〜400、既定10）。カメラは `look_at` の方向を向きます。
- `light`：`type`（`distant` 既定・`point`・`area`）、`position`・`look_at`、`intensity`（0〜200）、`color`（各0〜1）。`distant` は距離で暗くなりませんが、`point` と `area` は距離の2乗で暗くなるので、遠いときは強さを上げてください。
- `extra_lights`：`light` と同じ項目のライトを最大3つ追加します（ライトは合計4つまで）。Core 17.5.460 で、点光源と面光源を足すと同じ構図の画像の平均の明るさが約2倍になることを確かめました。
- `environment`：一様な環境光の強さ（0〜2、既定0.3、0で無し）。
- `environment_map`：環境光に貼る画像（HDRI）。Houdini 17.5 に付いている `kiara_noon`（晴れた昼の屋外）・`lenong`（街中）・`skylit_garage`（天窓のある屋内）のどれかか、読み込みフォルダにある画像（hdr・exr・rat・pic・tif・png・jpg）のファイル名を書きます。フォルダの画像はジョブにコピーしてハッシュを記録してから使います。`environment` が0より大きいときだけ使え、`environment` がその明るさになります。
- `environment_rotate`：環境画像を縦軸まわりに回す角度（-360〜360度、既定0）。
- `environment_background`：1にするとカメラにも環境画像が背景として写ります（既定0、背景は透明）。1のときは背景も写った画素に数えるので `coverage` は1になります。Core 17.5.460 で、豚の頭を 200×150 でレンダーして確かめました。`kiara_noon` で形の部分の色合いが一様な環境光のときと変わり、読み込みフォルダの .rat を背景つきで使うと背景まで写りました（どちらもジョブ全体で約17秒）。
- `resolution`：[幅, 高さ]（幅16〜640、高さ16〜480、既定 [320, 240]）。
- `samples`：画素あたりのサンプル数（1〜4、縦横同数、既定3）。
- `engine`：`raytrace`（既定）・`pbrraytrace`・`opengl`。`opengl` は Mantra の代わりに OpenGL ROP でビューポート品質の画を出します（速い下書き向け、`samples` は使いません、TOP の wedge ではレンダーできません）。

ワーカーはカメラ・ライト・Mantra ROP をジョブのHIPに保存し、そのHIPを開き直して全設定が要求どおりであることを確かめてから、開き直したHIPでレンダーします。出力先は `$HIP/render.png` 固定です。親プロセスはPNGを Houdini の外で読み直し、解像度、SHA-256、真っ黒でないことを照合します。応答の `render` に、明るさの平均・最大と、形が写った画素の割合（`coverage`）が入ります。`coverage` が小さすぎるときはカメラを近づけてください。レンダーを含むジョブの時間上限は105秒です。Core 17.5.460 では、ラバートイを最大設定（640×480、4×4サンプル、PBR、面光源）でレンダーして約27秒でした。例は [example_render.json](example_render.json) です。

#### 深度・法線などを別の画像で出す（aovs）

`render.aovs` に次の名前を並べると（最大6つ、重複なし）、Mantra がそれぞれを `artifacts/aov/<名前>.exr`（32ビット浮動小数、無圧縮）に書き出します。合成やデバッグに使えます。

| 名前 | 中身 |
| --- | --- |
| `depth` | カメラからの距離（Pz、1チャンネル） |
| `normal` | 面の向き（N、カメラ座標、3チャンネル） |
| `position` | 位置（P、カメラ座標、3チャンネル） |
| `diffuse` | 直接光の拡散成分（3チャンネル） |
| `specular` | 直接光の反射成分（3チャンネル） |
| `object_id` | オブジェクトの番号（Op_Id、1チャンネル） |

- `engine` が `opengl` のときと、`wedge` と一緒のときは使えません。
- Mantra は形が写った範囲だけを保存します（`data_window`）。画像全体の大きさは `resolution` と同じです。
- 親プロセスは各ファイルの SHA-256 を照合し、Houdini の外で全画素を読み直して、チャンネル数、画像の大きさ、チャンネルごとの最小・最大、数でない値の数を応答の `render.aovs` に返します。
- `turntable` と一緒に使うと、AOV は1枚目（`render.png` と同じ構図）だけ出します。
- Core 17.5.460 で、豚の頭を 160×120 で6種すべて出して約15秒、640×480 で `depth` と `normal` に3方向のターンテーブルを付けて約55秒でした。法線は -1〜1、深度は約4.5までの値が入っていました。

#### ターンテーブルとコンタクトシート（turntable）

`render.turntable` に 2〜12 の数を書くと、`render.png` のあとで、カメラを `look_at` のまわりに同じ高さ・同じ距離で等間隔に回して、その数だけレンダーします。1枚目は `camera` の位置そのままです。画像は `artifacts/turntable/view_00.png` から順に保存し、全部を左上から並べた `artifacts/contact_sheet.png` も作ります（6枚なら3列×2段）。

- 枚数×幅×高さは 921,600 画素まで（320×240 なら12枚、640×480 なら3枚）です。
- カメラが `look_at` の真上にあると回せないので断ります。
- 回したカメラは保存済みの HIP には残りません。HIP はいつもの1枚目の構図のままです。
- 親プロセスは各画像の大きさ・SHA-256・真っ黒でないことと、コンタクトシートの各マスが対応する画像と1画素ずつ同じであることを、Houdini の外で確かめます。
- ターンテーブルを含むジョブの時間上限は240秒です。Core 17.5.460 では、豚の頭を 160×120・2×2 サンプルで6方向レンダーして、ジョブ全体で約57秒でした。

### オブジェクトの配置と親子付け（scene）

`sop_graph_job` に任意の `scene` を付けると、ジョブ内のSOPノードを `/obj` のオブジェクトとして並べます（最大16個）。各オブジェクトは次の値だけを持ちます。

- `id`：オブジェクト名（`/obj/scene_<id>` になります）
- `source`：表示するSOPノードのID（このジョブのポリゴンのノード）。同じノードを何度でも使えます。
- `translate`・`rotate`・`scale`：オブジェクトの位置・回転（度）・拡大（変換の順は拡大→回転→移動、回転はXYZ）
- `parent`：親オブジェクトのID（先に書いたオブジェクトだけ）。親が動くと子も一緒に動きます。
- `visible`：0で非表示

各オブジェクトの中身は、ワーカーが作る Object Merge で `/obj/job_geometry/<source>` を読むだけです。パスは要求からは指定できません。`scene` があるときは `job_geometry` を非表示にするので、`render` を付けると配置したオブジェクトだけが写ります。BGEO・OBJ などの納品物は今までどおり `output` ノードの形です。

保存したHIPを開き直し、オブジェクト・親子・変換・読み込み元が要求どおりかを確かめます。応答の `scene` に、各オブジェクトの点数と、ワールド座標での外接箱（親の変換を含む）が入ります。例は [example_scene.json](example_scene.json) です（車体1つに車輪4つを親子付け）。

### AIが書いたVEXを使う（vex_wrangle）

`vex_wrangle`（1入力）と `vex_wrangle2`（2入力、2つ目は `point(1, ...)` などで読む）は Attribute Wrangle SOP です。AIが `code` にVEXを書けます。そのかわり、**cook の前に必ずMCPの使用者が承認します**。

- `code`：VEX（1〜4000文字のASCII。1ジョブで合計8000文字、VEXノードは4つまで）
- `run_over`：`point`（既定）・`primitive`・`vertex`・`detail`
- `max_points`：このノードが出してよい点数の上限（1〜20000、既定5000）。cook後に実際の点数を確かめ、超えたら止めます。下流の点数の見積もりにもこの値を使います。

承認の流れ：
1. MCPクライアントがエリシテーション（MCP 2025-06-18 以降）に対応している場合、サーバーはワーカーを起動する前に、VEXの全文とSHA-256をクライアントの承認画面に出します。使用者が「Run this VEX」に印を付けて承認したときだけジョブを始めます。拒否・取り消し・240秒の無応答では何も実行しません。待っている間に来た他の要求には「承認待ち」のエラーを返します。
2. 自動承認：使用者がサーバーを起動するとき環境変数 `BOUNDED_MCP_VEX_AUTO_APPROVE=1` を設定すると、承認画面を出さずに実行します。値は起動時に1回だけ読み、MCPのツール呼び出しからは変えられません。
3. どちらでもない場合（承認画面に対応していないクライアントで、自動承認も無し）は、ワーカーを起動せずに理由を返します。

応答の `vex_approval` に、承認の種類（`approved_by_user` または `auto_approved_by_server_setting`）とVEXのSHA-256が入ります。

承認とは別に、VEXから外へ出る道は検査で先に断ります。Houdini の文字列パラメータでは `` ` `` が HScript として実行されることを Core 17.5.460 で確かめたため、`` ` `` と `$` は使えません。`#include` は `<math.h>` と `<voplib.h>` だけ、`#pragma` は不可、ファイルを書く `pcwrite` は不可です。文字列に `/` `\` `:` を含めることもできないので、ファイルや他のノードのパスは指定できません。それでもVEXは形を自由に変えられ、重いループはメモリを使うので、承認画面では中身を読んでから承認してください。ジョブは時間上限（45秒）で止まります。

VEXのコンパイルエラーと点数超過は、応答の文面にそのまま返るので、AIはVEXを直して送り直せます。例は [example_vex.json](example_vex.json) です。

### 地形（ハイトフィールド）

`hf_` で始まる15種は Houdini のハイトフィールド（2次元の高さボリューム）を扱います。`hf_create` で作り、ノイズ・歪み・段丘・ぼかし・クリップ・崩落・熱侵食・模様・変形・マスクを重ね、最後に `hf_to_mesh` でポリゴンにします。ハイトフィールドは `hf_` ノードの間だけを流れ、ジョブの出力はポリゴンでなければなりません。`hf_project` だけは2つ目の入力にポリゴンを取り、その形を高さとして写します（既定は上面を写す `max`）。`hf_layer` は2つのハイトフィールドを合成します。

- 解像度は `size`（各辺1〜200）÷ `grid_spacing`（0.02〜10）で決まり、ボクセル数を点数の見積もりに使います。1ノードあたり20000ボクセル（例：28×28を0.2間隔）までです。`hf_to_mesh` の点数は同じかそれ以下（`lod` で減らせます）です。
- マスク系（`hf_mask_feature`・`hf_mask_occlusion`）は `mask` 層を書き、後に続くノードはその層で効き方が変わります。
- 層の名前は `height` と `mask` に固定です。
- 水による侵食（`heightfield_erode_hydro`）は、Core 17.5.460 で単体では内部の層が足りずに失敗するため外しました。フレームを進めて解く `heightfield_erode` も、1フレームで評価するジョブでは何も起きないので外しています。

Core 17.5.460 では、約2万ボクセルに熱侵食200回・崩落200回・ぼかし50回などを重ねた最大級のジョブで約14秒でした。例は [example_terrain.json](example_terrain.json) です。

### 破壊とUVの追加

- `boolean_fracture`：1つ目の入力（閉じた形）を、2つ目の入力の面で切り分けます。破片には `name` 属性が付きます。
- `fracture_points` と `voronoifracture`：`fracture_points` が形の中に破壊用の点（`count` 1〜200）を作り、それを `voronoifracture` の2つ目の入力に渡します。
- `rbd_fracture`：RBD Material Fracture 2.0（コンクリート）で、`pieces`（2〜30）と `seed` を指定します。Core 17.5.460 で測ると、指定1つにつき破片が約5個でき、大きさを変えても数はほぼ同じでした。欠け（chipping）は細かさが絶対寸法で決まり、大きな物ほど点が増えて見積もれないため使いません。内部の補強材（拘束）も出しません。
- `fractal`：細分化しながら凹凸を付けます（`divisions` 1〜4、点数は4の `divisions` 乗倍まで）。
- `uv_project`：`planar`・`spherical`・`cylindrical` の投影でUVを付けます（位置・回転・拡大で投影の向きを決めます）。
- `uv_autoseam` と `uvflatten` の `seams`：`uv_autoseam` は自分のノードIDの名前でシーム（辺グループ）を作ります。`uvflatten` の `seams` にそのIDを入れると、そのシームで切り開いて展開します。`seams` に指定できるのは上流の `uv_autoseam` だけです。
- `uv_fuse`：近いUVをつなぎます（`distance`）。

Core 17.5.460 で8件を確認しました。RBD破壊が一番重く、ブタの頭（2886点）を30指定で割って約23秒でした。例は [example_fracture_uv.json](example_fracture_uv.json) です。

### マテリアル（materials）

`sop_graph_job` に任意の `materials`（最大8個）を付けると、`/mat/job_mat_<id>` に Principled Shader 2.0 を作ります。指定できるのは次の数値だけで、テクスチャのパスやシェーダーの種類は受け付けません。色はリニアの0〜1です。

| キー | 意味 | 範囲（既定） |
|---|---|---|
| `base_color` | 基本色 | 各0〜1（0.2, 0.2, 0.2） |
| `use_point_color` | 形の `Cd` 属性を基本色に掛ける | 0/1（1） |
| `roughness` | 粗さ | 0〜1（0.3） |
| `metallic` | 金属感 | 0〜1（0） |
| `reflectivity` | 反射の強さ | 0〜1（1） |
| `ior` | 屈折率 | 1〜3（1.5） |
| `coat`・`coat_roughness` | クリアコートとその粗さ | 0〜1（0） |
| `sheen` | 布のような光沢 | 0〜1（0） |
| `transparency` | 透過（ガラスなど） | 0〜1（0） |
| `opacity` | 不透明度 | 0〜1（1） |
| `emission_color`・`emission_intensity` | 発光色と強さ | 各0〜1（黒）、0〜10（1） |
| `subsurface` | 表面の下に入って広がる光の割合（肌、ろう、葉）。Mantra だけで見えます | 0〜1（書かなければ設定しない） |
| `subsurface_color`・`subsurface_distance` | その光の色と広がる距離（シーンの長さの単位） | 各0〜1、0〜10（`subsurface` と一緒のときだけ） |

割り当て方は2つです。`output_material` にマテリアルのIDを入れると `job_geometry` オブジェクトに、`scene` の各オブジェクトの `material` に入れるとそのオブジェクトに付きます。保存したHIPを開き直し、全マテリアルの値と割り当てが要求どおりかを確かめます。`render` を付けるとマテリアルの付いた姿をレンダーできます。BGEO・OBJ・GLB にはマテリアルを書き出しません（HIPにだけ入ります）。

Core 17.5.460 では、車体に金、車輪にゴムを付けた配置をPBRでレンダーし（約15秒）、ラバートイに発光マテリアルを付けると画像の明るさが上がることを確かめました。例は [example_materials.json](example_materials.json) です。

### ファイルを読み込む（list_import_files と file_import・alembic_import）

決めたフォルダにあるジオメトリのファイルを、ジョブの中で読み込めます。フォルダはサーバーを起動するときに環境変数 `BOUNDED_MCP_IMPORT_DIR` で指定します。AI が指定できるのは、そのフォルダの直下にあるファイルの名前だけです。

- `list_import_files`（引数なし）：フォルダの中の読めるファイルの名前と大きさ、`sha256` を返します。`assembly_job` の部品・骨格、`weights_from`、`joint_axes` の参照、テクスチャは、ファイルを `{"file", "sha256"}` で指定するので、ここで得た値をそのまま使えます（256 MB を超えるファイルは `too_large` になり、`sha256` は `null` です）。Houdini は起動しません。.glb は `assembly_job` の部品と骨格にだけ使えます（`node` が `assembly_job`）。
- `file_import`：File SOP で bgeo・bgeo.sc・obj・ply・stl・fbx を読みます。FBX は、中のメッシュをすべてワールド座標（オブジェクトの位置と親子の変換を反映）で読み、オブジェクトごとに `name` 属性が付きます。骨・アニメーション・カメラ・ライトは読みません。
- `alembic_import`：Alembic SOP で abc を、Houdini のポリゴンとして `frame` のフレームで読みます。
- どちらも `max_points` に点数の上限を書きます。読んだ点数がこれを超えるとジョブが止まります。
- 大きなファイルの一部だけを使う：`keep_names`（`name` 属性の値）と `keep_groups`（入力のプリミティブグループ）は、`names` に書いた1〜16個の名前（英数字と _、空白1つで区切る。ワイルドカードや式は使えません）のプリミティブだけを残します（`keep_selected: 0` で逆に消します）。どちらも `max_points`（2万点まで）を宣言し、計算後に点数を照合します。`file_import` は、つなぐ先が `keep_names`・`keep_groups` だけのときに限り、`max_points` を30万点まで宣言できます（ほかのノードへ直接つなぐときは今までどおり2万点まで）。グラフ全体の見積りの上限（40万点）はそのまま数えます。Core 17.5.460 で、6.2万点の汎用ファイル（格子・箱・円柱）から name で箱と円柱（20面・32点）、グループで箱の上面（1面・4点）を取り出せること、残した点数が宣言を超えるときと、ファイルの点数が `file_import` の宣言を超えるときに止まることを確かめました。

ファイルは、ハッシュを取りながら `artifacts/imports` にコピーしてから読みます。ノードには `$HIP/imports/<名前>` が入るので、保存した HIP とその入力はまとまったまま持ち運べます。1ファイルの上限は 256MB です。Core 17.5.460 で次の動きを確認しました。
- obj・bgeo.sc・ply・stl・abc をそれぞれ読む
- 2つのファイルをマージする
- 上限を超えた点数でジョブを止める
- フォルダに無いファイルを断る
- 2つのオブジェクト（親子あり）の FBX を読み、Transform で動かして FBX と OBJ に書き出す（約6秒）

読み込み・SOP での編集・`exports` での書き出しを1つのジョブで行えば、OBJ や FBX を「読んで直して別名で保存する」流れになります。元のファイルは書き換えません。

### 前のジョブの出力を使う（job_output）

`job_output` ノードは、このサーバーで先に成功したジョブの `geometry.bgeo.sc` を、ジョブID（32桁の16進）と、そのジョブの応答の `files` にある SHA-256（64桁の16進）だけで指定して読み込みます。パスは受け取りません。ワーカーを起動する前に、そのジョブの PROCESS.json の `sop_readback_verified` が true、RESULT.json の `own_bgeo_reloaded` が true で同じ SHA-256 を記録していること、ファイルがいまも同じ SHA-256 であること、記録された点数が `max_points` 以下であることを確かめます。どれかが違えば理由を返して止めます。ワーカーはファイルを `artifacts/imports/job_<ジョブID>.bgeo.sc` にコピーし（ここでも SHA-256 を照合）、File SOP がそのコピーを読みます。読み込みフォルダーの設定は要りません。 `part` に部品の id を書くと、前の `assembly_job` の部品（`parts/<id>.bgeo.sc`）を、`parts[].copy.converted.sha256`（.bgeo の部品なら `parts[].copy.sha256`）で読みます。骨付きの GLB・FBX を、ウェイトごと `sop_graph_job` で加工するときに使います。

```json
{"id": "part_a", "type": "job_output", "params": {"job": "<ジョブID>", "sha256": "<geometry.bgeo.sc の SHA-256>", "max_points": 4000}}
```

### 部品を1つのシーンに並べる（assembly_job と assembly_estimate）

`assembly_job` は、検証済みの部品を最大32個、1つの新しい HIP（`artifacts/assembly.hip`）に並べます。各部品は前のジョブの出力（`{"job": ID, "sha256": ...}`）か、読み込みフォルダーの .bgeo/.bgeo.sc、またはスキン付きの .fbx/.glb（`{"file": 名前, "sha256": ...}`、下の「スキン付きの FBX・GLB を部品と骨格に使う」）で指定し、移動・回転・拡大と `max_points`（1部品300,000点まで、合計300,000点まで。読み込んで並べるだけのジョブの上限で、形を作るジョブの上限とは別です）を付けます。ワーカー起動前に出どころとハッシュを確かめ、コピー時にもう一度照合し、部品ごとに /obj のオブジェクトを作って保存し、開き直して点数・面数・トポロジーと位置のハッシュ・変換値を比べます。`assembly_estimate` は同じ引数で、Houdini を起動せずに各部品の記録済み点数と合計を返します。

**進み具合と、失敗した段階。** `assembly_job` は、入力の検査（`input_check`）、組み立て（`assembly`）、保存した HIP の開き直し（`reopen`）、書き出し（`export`、指定したときだけ）、報告（`report`）、Houdini の外での最終照合（`final_check`）の順に進みます。成功した応答の `stages` に各段階の秒数が入ります。失敗や時間切れのときは、エラー文の最後に `Failed stage: reopen (...)` のように、止まった段階が付きます。クライアントが `tools/call` の `_meta.progressToken` を送ったときは、段階が変わるたびに MCP の `notifications/progress` を送ります。送らないクライアントへの動作は変わりません。

**組み立てた HIP の中を調べる（inspect_assembly）。** `inspect_assembly` に `{"job": ジョブID}` を渡すと、前の `assembly_job` が作った HIP を新しい Houdini で開き、何に依存しているかと、どこを編集できるかを返します（ジョブ枠を1つ使います）。元のジョブのファイルは変えません。HIP だけを新しいフォルダーにコピーし、シーンが名前を出しているファイルだけを横に置いて、全部の部品とバリアントを調理し直します。点の数・面・位置が元のジョブと同じでなければ失敗にします。

- `dependencies.files`：`$HIP` からの場所、SHA-256、それを読むパラメータ。`external` と `external_count` は外のファイルや HDA への依存です。0 なら `self_contained` が `true` で、別のフォルダーに移しても開けます
- `parts`：部品ごとのオブジェクト、元の入力、ノードの順番と役割。`edit: false` のノードはスキンの対応を保つためのもので、触らないほうがよい場所です
- `editable`：編集に向くパラメータと今の値（部品の位置・回転・大きさ、部品のファイル、モーフの重み）
- `bones.listed`：骨の親・位置・回転。`variants`：それぞれが見せる部品
- `probes`：モーフの重み1つと骨1本を試しに動かし、形が付いてくるかを見た結果です。値は元に戻します

#### 既存の骨とスキンウェイトを引き継ぐ（rig と skin）

骨は `/obj/Rig` の Bone オブジェクトとして作り直します。骨の情報は次のどちらかから取ります。

- `rig.skeleton`：読み込みフォルダーの骨格 JSON（`{"file": 名前, "sha256": ...}`）。骨のリスト、`{"bones": [...]}`、`{骨名: 骨}` のどれでもよく、各骨は `id` か `name`、位置（`head`・`position`・`origin`・`translate` のどれか）、任意で `tail`・`parent`（親のない骨は複数可）・`basis` を持ちます。ほかのキーは無視します。位置の単位（m・cm・mm）は、引数の `rig.unit` か、骨格 JSON のトップレベルの `"unit"`（`{"unit": "cm", "bones": [...]}` のように骨と同じ階層）で指定します。両方あって食い違うときは、ワーカーを起動する前に `rig.unit` の場所つきで拒否します。どちらも無ければ m です。結果の `unit` と `unit_from` に、使った単位とその出どころが出ます。`basis`（3×3 の回転。行・列のどちらの並びでもよく、1つの軸が骨の向きに沿っていること）があれば、骨のロールをそれに合わせます。basis を持つ骨すべてが同じ並び（すべて行、またはすべて列）で読めるときだけ使います。1本でも読めない骨がある（回転でない、骨に沿う軸がない、行と列で違うロールになる）ときや、行と列が混ざるときは、ファイルの basis が別の決まり（親からの相対など）だと見なして、どの骨にも使いません。そのときは結果が `basis_used: false` になり、`basis_reason` に理由を出します（変形は捕捉変換を差し替えるので、ロールに関係なく正しく動きます）。
  `rig.parametric` を付けると、関節の表から体の比率を変えます（`rig.skeleton` が必要で、`add_chains` とは別のジョブにします）。`joints` に骨ごとの新しい静止時の `head`・`tail`（m、片方だけでも可）、`sections` に骨のまわりの太さの倍率（0.1〜10）、`mirror` に `{"axis": "x", "pairs": [[左, 右], ...]}` か `{"axis": "x", "replace": ["_L", "_R"]}` を書くと、片側だけ書いた骨の反対側を鏡写しで埋めます。表に無い骨は親に運ばれます（head は親の写像で動き、長さは保ったまま親と一緒に向きを変えます）。骨の名前や本数は決めていないので、どの骨格でも使えます。
  骨ごとに、古い向きから新しい向きへの最小の回転、骨の向きの伸び（新しい長さ ÷ 古い長さ）、まわりの倍率からなるアフィン写像を作り、各点は自分のウェイトでその写像を混ぜて動きます。delta のモーフは写像の線形部分で、position のモーフと捕捉変換は写像そのもので動きます。ウェイトと面の構成は変えず、書き直したあとで確かめます。同じ処理を変化なしの表でも走らせ、どの点も動かないこと（1e-9 以下）を確かめます。そのあと表を骨格の静止時として骨を作り、捕捉変換を作り直すので、静止時に点が動かないこと、ウェイトのハッシュ、`test_pose`、GLB の逆バインドの検査はすべて新しい比率で行います。応答の `rig.parametric` に、動いた骨、長さの比、鏡写しの差、部品ごとのいちばん大きい移動、骨の親・向き・行列式の検査が入ります。英数字と `_` 以外を含む骨名（`mixamorig:Hips`、`spine.001` など）は `_` に置き換えた名前で Houdini に作ります（置き換えは結果の `renamed_bones` に出ます）。`tail` が無い骨は最初の子の位置へ向けます。
  読み方を推測に任せたくないときは、`rig.basis` に `{"read_as": "rows" か "columns", "along": "+X"〜"-Z"}` を書いて決まりを明示します。`rows` はファイルの各行が1本の軸（X・Y・Z の順）、`columns` は各列が1本の軸で、`along` は head から tail へ向けるつもりの軸です。明示すると、basis を持つ骨はすべてそこからロールを取ります。関節の軸が骨の向きからずれている骨（人型の関節表によくあります）も使い、骨は tail を向いたまま、ずれの角度を `basis_off_axis_examples`・`basis_max_along_angle_deg` に出します。`export.joint_axes: "skeleton"` も同じ読み方を使い、ずれていても断りません（`joint_axes_detail.off_axis_bones`）。明示しないときに見つけた読み方は、`joint_axes_detail.as_rig_basis` に `rig.basis` の決まりで書いた形でも出ます（`joint_axes_detail.read_as` は内部の名前で、`rows` と `columns` が逆になっています）。そのまま `rig.basis` に写せます。英数字と `_` 以外を含む骨名（`mixamorig:Hips`、`spine.001` など）は `_` に置き換えた名前で Houdini に作ります（置き換えは結果の `renamed_bones` に出ます）。`tail` が無い骨は最初の子の位置へ向けます。
- 骨格ファイルなし：形状の捕捉領域から、領域ごとに1本の骨（階層なし）を置きます。**捕捉領域（cregion）を既定のまま使った形状だけ**に使えます。領域の中心・回転・拡大を変えた形状は骨を置けないので、「only capture regions left at their defaults can be used; give a skeleton file」と拒否します。そのときは骨格ファイルを渡してください。

骨は先端へ向かって -Z を向くので、`test_pose` で腕を振るときは X か Y 軸まわりに回します。捕捉領域の書式は `<骨>/cregion` または `<骨>/cregion N`、捕捉ルートは `../..`（骨と同じネットワーク）に対応します。`skin: true` の部品は、形状に入っている boneCapture ウェイトをそのまま使って Bone Deform で変形します（移動・回転・拡大は指定できません）。変形の前に、捕捉変換を作り直した骨に合わせて差し替えます。Rig の中に作った較正用の形状（`capture_calibration`）で Capture Proximity が骨の既定の領域を測り、部品ごとに固定の SOP（Capture Attribute Unpack → Attribute Copy でディテール属性をコピー → Capture Attribute Pack）でその変換を写します。点ごとの領域番号とウェイトは変えず、ハッシュで変わっていないことを確かめます（結果の `recaptured: true`・`weights_unchanged`）。これで、元の形状を捕捉したときの領域の形や骨のロールが違っても、点は骨の静止姿勢からの動きどおりに動きます。元の捕捉変換のままだったら静止姿勢でどれだけずれたかは `original_capture_rest_max_error` に出ます（参考値）。確かめる内容は、捕捉領域の骨がすべて骨格にあること、各領域が骨の近くにあること（骨格の位置や単位の誤りを拒否）、静止姿勢で点が動かないこと（1e-4 以内）、ウェイトの合計・影響数・ハッシュです。`test_pose`（1本の骨を最大90度回す）を付けると、Houdini の変形結果を同じウェイトから計算した線形ブレンドスキニングと比べます（1e-3 以内）。`names` を付けると、その name 値のプリミティブだけを残します（無い名前は拒否）。`groups` を付けると、元の形状に入っているプリミティブグループのどれかに属するプリミティブだけを残します（無いグループや空のグループは拒否）。`names` と一緒に書くと、どちらかに当てはまるものを残します。Core 17.5.460 で、箱と円柱の形状から上面のグループだけ（1面・4点）、上面のグループと円柱の name（15面・28点）を残せること、無いグループを断ることを確かめました。1部品は300,000点までです。

#### スキン付きの FBX・GLB を部品と骨格に使う

読み込みフォルダーのスキン付きの .fbx（バイナリでも ASCII でも）と .glb を、部品の `source` と `rig.skeleton` にそのまま指定できます（`{"file": 名前, "sha256": ...}`）。同じファイルを両方に指定するのがふつうの使い方です。

GLB のメッシュの primitive が、それぞれ自分の頂点の配列を持っていてもかまいません（属性の種類とモーフの数がそろっていれば、primitive の順に頂点をつなぎ、面の番号をずらして1つの形にします）。読み込んだ点にはどれも、元の場所を表す整数の点属性 `glb_mesh`（メッシュの番号）・`glb_primitive`（primitive の番号。頂点の配列を共有するメッシュでは 0）・`glb_vertex`（その配列の中の頂点の番号）が付きます。同じ位置に重なった頂点も別の点のまま残り、この3つで元の頂点に戻せます。

`export.glb_patch`（`{"reference": {"file", "sha256"}}`、スキン付きの部品の元になった .glb）を付けると、そのファイルのスキンだけを差し替えた写し `export/patched.glb` を書きます。変えるのは、スキンの骨の一覧（元の骨の後ろに、リグで足した骨ごとに親の下へ新しいノードを1つ足します）・逆バインド行列・スキン付き primitive の `JOINTS_0`/`WEIGHTS_0` だけです。新しいデータはバイナリの後ろに足し、元のバイト列はそのまま残すので、位置・法線・すべての UV・モーフ・面の番号・画像のバッファビューは1バイトも変わりません。ノード・メッシュ・マテリアル・テクスチャも、子の追加とスキンの属性の付け替えのほかは元のままです。ウェイトは、組み立てた部品の boneCapture を `glb_mesh`/`glb_primitive`/`glb_vertex` で元の頂点ごとに探して入れます（4本まで、合計1に直します）。書いたあとで読み直し、元のバイト列のハッシュ、ほかのアクセサーとノード、骨がバインドの姿勢にあること、書いたウェイトを照合します。部品を動かした場合や、元の頂点が部品に足りない場合（`names` で一部だけ使ったときなど）、元の骨とリグの骨の位置がずれている場合は断ります。Core 17.5.460 で、円柱と板の2つの primitive（それぞれ自分の頂点、UV 2つ、モーフ、埋め込み画像）を持つ汎用の GLB に、板へ2本の骨を足して書き出し、元のバッファビュー18個が同じバイトで、ウェイトが変わったのは板の9頂点だけ、骨を足さないときはウェイトも元と同じであることを確かめました。

- **Houdini を起動する前**（`assembly_estimate` でも同じ）に、サーバーが Python だけでファイルを読み、部品ごとに `skinned_file` を返します：形式、メッシュごとの点数・面数・スキンの有無・モーフ名、骨の数と親子の木（`joints`・`roots`）、ウェイトを持つ骨（`weighted_joints`）、1点あたりの最大影響数（`max_influences`）、読み込む点数（`loaded_points`）、ファイルの SHA-256。点数が `max_points` や上限を超えると、ここで断ります。GLB の部品は、使うメッシュごとにそのメッシュ名が name の値になり、グループは持ちません。そのため、部品の `names`・`groups` と `rig.chain_weights` の `names`・`group` が満たせないときも、ここで断ります。断るときは、選べるメッシュ名を示します。`export.colliders` と `export.render.pose` の骨が骨格にも `rig.add_chains` にも無いときも、ここで断ります。見積りの応答には、検査した `export` も入ります。.glb の部品では、骨ごとの頭の位置（`joints[].head`）と、スキン付きメッシュの範囲（`meshes[].bounds`）も返します。どちらも休止姿勢のワールド座標（m）で、足す骨列、当たり判定、レンダーのカメラの位置決めに使えます。
- **モーフ**：ファイルにブレンドシェイプがあるのに部品に `morphs` が無いときは、どのメッシュのどのモーフかを書いて断ります（黙って捨てません）。`"morphs": {"prefix": "morph_"}` を付けると、各ターゲットを `morph_<名前>` の点属性（休止形からのずれ）として取り込み、下の「形状に入っているモーフを使う」と同じ仕組みで Blend Shapes にします。
- **FBX**：ワーカーの中で Houdini 17.5 の FBX 読み込み（`hou.hipFile.importFBX`。アニメーション・カメラ・ライト・マテリアルは読まない）を使います。スキンの付いたメッシュごとに、捕捉済みの休止形（Capture Override の出力）を点の順番のまま取り出し、メッシュ名を `name` に入れてまとめます。骨はファイルの骨（null）の位置と向きで作ります。骨のワールド変換がファイルのバインド行列（Cluster の TransformLink）と 1e-3 より違うとき（バインド姿勢で保存されていないとき）は断ります。取り込んだウェイトはファイルの値と点ごとに比べます（1e-5 以内、結果の `copy.converted.meshes[].weight_max_error`）。
- **GLB**：サーバーの GLB 読み取り（`glb_io`）で、skin・joints・weights・inverseBindMatrices を読みます。骨の休止姿勢とバインド行列が 1e-3 より違うときは断ります。三角形はファイルの順番のまま（Houdini の時計回りに向きを直して）作り、ウェイトは Capture Attribute Pack で捕捉属性にします。こちらも点ごとにファイルと比べます。
- **使う骨が違う部品**：同じ骨格から書き出したスキン付きファイルでも、ウェイトのある骨だけを持つことがよくあります（剣は手の骨だけ、兜は頭の骨だけ）。部品どうしで捕捉の表が違うときは、Houdini で組み立てる前に、骨の名前で1つの表にそろえます。表の順番は、最初のスキン付き部品の骨の順番のあとに、ほかの部品が足す骨を部品の順に並べたものです（最初の部品の番号は変わりません）。書き直した部品は `artifacts/aligned/<id>.bgeo.sc` に置き、点ごとの（骨, ウェイト）の組が書き直す前と同じことを確かめます。結果の `rig.aligned_regions` に、表の骨の数と、部品ごとの書き直しの有無・足した骨の数・ファイルの SHA-256 が入ります。体と装備を別々のファイルにして、1つのシーン・1つの FBX/GLB にまとめ、`variants` で表示を切り替えられます。
- 確かめた例（汎用の試験データ）：骨17本の人型の体（814点）と、同じ骨格で頭・胸・右手・左前腕だけにウェイトを持つ装備4つ（1〜4本、24〜208点）の FBX を、5つの部品として1つのジョブにまとめました。装備4つの表を17本にそろえ、ウェイトは書き直しの前後で同じ、休止姿勢のずれ 1.3e-7 以下、右手を30度回した `test_pose` は Houdini 1.7e-7・GLB 1.8e-7・FBX 2.1e-7 で、表示の組み合わせ3つ（体だけ、武器つき、全部）の `variants.json` も書き出せました。
- スキンの無いメッシュは、スキン付きの部品には入れず、`static_meshes_left_out` に名前を出します。`skin` を付けない部品にすると、すべてのメッシュをオブジェクトの変換を反映した形で読みます（捕捉は捨てます）。
- 取り込んだ形状は `artifacts/parts/<id>.bgeo.sc` に、元のファイルは `artifacts/sources/<id>.fbx` などにコピーし、両方のハッシュを結果に書きます。単位はファイルのもの（FBX は Houdini の読み込みが変換した値、GLB はメートル）なので、`rig.unit` は付けられません。骨名が Houdini のノード名に使えない文字を含むときは、ノード名を直し、元の名前を `renamed_bones` に出します。
- 確かめた例（汎用の試験データ）：3本の骨の円柱の腕と先端の板2枚（428点）の FBX・GLB をそれぞれ部品と骨格にして、ウェイトの差 0、休止姿勢のずれ 1.2e-7、`test_pose` 1.6e-7。モーフ2つの付いたバイナリ FBX（336点）はモーフを保ち、各モーフの差 2.6e-9 以下。モーフ指定なしと点数超過は Houdini を起動する前に断りました。

#### 既存の骨に骨の列を足して、範囲を限ってウェイトを付ける（add_chains と chain_weights）

揺れ物などのために、`rig.skeleton`（JSON・FBX・GLB のどれでも）の骨はそのまま残し、骨の列を足せます。

- `rig.add_chains`：`[{"parent": 既存の骨の名前, "bones": [{"name", "head", "tail"}, ...]}, ...]`。列の最初の骨は既存の骨の子、次の骨は前の骨の子になります。位置はメートル（シーンの単位）。足す骨は全部で128本まで、1列32本まで、32列まで。名前は英数字と _ で、既存の骨と同じ名前や、無い親の骨は Houdini を起動する前に断ります。
- 骨を作ったあと、既存の骨の名前・親・位置と向き（バインドと休止姿勢）が足す前と同じかを確かめ、違えば止めます（結果の `rig.existing_bones`）。足した骨は `rig.added_bones` に出ます。
- `rig.chain_weights`：`[{"part", "group" または "names", "chains", "root_blend", "from", "max_influences", "radius"}, ...]`。範囲は点グループ（無ければプリミティブのグループ）か、`name` 属性の値のリストで決めます。範囲の点だけに、選んだ列（`chains` は `add_chains` の番号、省くとすべて）のウェイトを付けます。
  - 点ごとに一番近い列を選び、その列の骨に沿ってウェイトを付けます（骨の真ん中で1、関節をまたいで隣の骨と直線的に分け合う）。
  - `blend_chains: true` にすると、一番近い列だけでなく近い2本の列を、距離の逆数で混ぜます（列の上の点はその列だけ、2本の真ん中では半分ずつ）。スカートのように円周に並んだ列のあいだで、ウェイトがなめらかにつながります。列が1本しか無いときは今までどおりです。
  - `keep_attribute` に部品の float の点属性（0〜1）の名前を書くと、点ごとにその割合だけ元のウェイトを残します（ウェイト = keep × 元 + (1 − keep) × 列のウェイト）。0〜1 をはみ出す値と、属性が無いときは断ります。どちらも `weights_from` とは一緒に使えません。混ぜたあとも `max_influences` 本に絞って合計1に直し、範囲の外の点は1ビットも変えません。Core 17.5.460 で、円柱の腕の2枚の板（56点）に2本の列を付け、`blend_chains` で40点が2本目の列の骨も持つこと、keep=1 の8点が元のウェイトのまま、keep=0 の16点が混ぜただけのウェイトと同じで、範囲の外の372点がどの場合も同じであることを確かめました。
  - 列の根元から `root_blend` m の間は、列のウェイトが0から1へ上がり、残りは列の親の骨（`"from": "parent"`、既定）か、その点の元のウェイト（`"from": "original"`）に残ります。
  - そのあと大きい順に `max_influences`（4 か 8、既定 4）個だけ残し、合計を1にします。
- `radius`（m、既定 0 は制限なし）：範囲の点のうち、いちばん近い列から `radius` の半分までは列のウェイトをそのまま使い、そこから `radius` までで点の元のウェイトへ少しずつ戻し、`radius` より遠い点は元のウェイトのままにします。体を一周する紐のように、範囲の一部だけを揺らしたいときに使います（列の根元の側は `root_blend` で、列から離れた側は `radius` でなじませます）。
- 範囲の外の点は、元のウェイトを1ビットも変えません。部品ごとに書き換えた形状 `artifacts/chains/<id>.bgeo.sc` を読み直し、範囲外の全点の（骨, ウェイト）が元と同じことを確かめます（結果の `rig.chain_weights.<id>.outside_unchanged`）。範囲どうしが同じ点を含むときは断ります。捕捉の表には足した骨の領域を最後に加えるので、元の領域の番号は変わりません。
- 確かめた例（汎用の試験データ）：3本の骨の円柱の腕と先端の板2枚（428点）の FBX と GLB それぞれに、先端の骨の子として3本ずつの列を2つ足し、板の名前で範囲を限りました。骨は9本、既存の3本の変化は 0（GLB は 4.4e-16）、範囲外の372点はビット単位で同じ、範囲の56点のうち48点が変わり、合計1からのずれ 3e-8、休止姿勢のずれ 7.6e-7、足した骨を30度回した `test_pose` 7.6e-7。
- **ウェイトを別の形状から受け取る（`weights_from`）**：範囲に `"weights_from": {"job": <32桁のジョブID>, "sha256": ...}`（前のジョブの `geometry.bgeo.sc`、`job_output` と同じ照合）か `{"file": <読み込みフォルダの .bgeo・.bgeo.sc>, "sha256": ...}` を書くと、列から計算する代わりに、その形状のウェイトを点番号で範囲の点に移します（このとき `chains`・`root_blend`・`from` は書きません。`max_influences` は使います）。パスは受け取りません。
  - ウェイトの形は2つです。`prefix` を省くと、その形状の `boneCapture`（Houdini の捕捉）を読みます。`"prefix": "w_"` のように書くと、`w_<骨の名前>` という1成分の float 点属性を骨ごとのウェイトとして読みます（他のソフトや VEX で作ったウェイトを渡すとき）。
  - 骨の名前は、その部品に捕捉の領域がある既存の骨か、足した骨に限ります。それ以外の名前があれば断ります。
  - 点数が部品と違うとき、または同じ番号の点の位置が 1e-5 m より離れているときは断ります（結果の `position_max_difference`）。ジョブの点数は Houdini を起動する前に、位置はワーカーで照合します。範囲の点にウェイトが1つも無いときも断ります。
  - 受け取った形状は `artifacts/weights/<部品>_<範囲の番号>.bgeo.sc` にコピーして SHA-256 を照合します。範囲外の点が1ビットも変わらないことの照合は同じです。
  - 確かめた例：上の腕の板の範囲（56点）に、`boneCapture` の形・`w_` 属性の形・前のジョブの出力の3通りでウェイトを渡すと、どれも 48点が変わり、範囲外の 372点は同じ、和の誤差 3e-8 でした。点数の違う形状（336点）と、1点を 1 mm ずらした形状は断りました。
- **書き出しと読み直し**：`export` を付けると、足した骨も含めて FBX・GLB に書き出します（Houdini 17.5 の glTF ROP はスキンを書けないので、GLB はサーバーが書きます。下の「GLB」の節）。書いたファイルを読み直して、次を確かめて結果に出します。
  - 骨の数・名前・親子（`fbx.skeleton`・`glb.skeleton` の `names_parents_match`）、骨の位置（`fbx.bone_position_max_error`、`glb.joint_matrix_max_error`）
  - 点ごとのウェイト（`weight_max_error`、1e-3 以内）と休止形（`vertex_max_error`・`position_max_error`）
  - `test_pose` の骨（足した骨でもよい）を回したときの GLB のスキニングと Houdini の変形の差（`glb.test_pose.vertex_max_error`）と、回した骨とその子孫にウェイトを持たない点が GLB でも Houdini でも動かないこと（`unmoved_vertices`・`unmoved_max_motion`、休止形の照合と同じ 1e-4 以内）。範囲外の点は足した骨にウェイトを持たないので、ここに含まれます。
  - FBX でも同じ姿勢を、Houdini を使わずにファイルだけから計算して比べます（`fbx.test_pose`）。各 Model の `Lcl Translation`・`Lcl Rotation`（`RotationOrder` どおり）・`Lcl Scaling`・`PreRotation`・`PostRotation` と親子から骨のワールド変換を作り、回した骨にだけ Houdini と同じワールドの変化を与えて、Cluster の `TransformLink`（バインド）とウェイトでスキニングします。差は `vertex_max_error`（1e-3 以内）、休止の骨とバインドの差は `bind_rest_max_error`、動かないはずの点は `unmoved_vertices`・`unmoved_max_motion`（1e-4 以内）です。ピボットやオフセットを持つ FBX は計算できないので断ります（このサーバーの書く FBX は持ちません）。
  - ファイルの大きさと SHA-256（`export.files`）
- 確かめた例（FBX の姿勢）：同じ書き出しで、FBX から計算した姿勢と Houdini の差は 8.4e-7、休止の骨とバインドの差 1.3e-7、動かないはずの 408〜416 頂点の動き 7.2e-7 でした。
- 確かめた例（続き）：上の腕に列を足して書き出すと、FBX 約70 KB・GLB 約22 KB、骨 9本で名前と親子が一致、ウェイトの差 2e-8 以下、骨の位置 1.3e-7、足した骨（pa1、pb2）を30度回した差 7.2e-7、動かないはずの 408〜416 頂点の動き 7.2e-7（Houdini の変形の丸め）。書き出した FBX・GLB をもう一度部品として要約すると、骨 9本・ウェイトを持つ骨 9本・428点でした。

#### 形状に入っているモーフを使う（morphs）

部品に `morphs` を付けると、形状にすでにある3成分の点属性からブレンドシェイプを作ります。属性は `{"attributes": ["delta_smile", ...]}` で名前を並べるか、`{"prefix": "delta_"}` で接頭辞を指定します（モーフ名は接頭辞を除いた残り）。`kind` は `delta`（P からの差分、既定）か `position`（目標の位置）で、1部品16個までです。モーフごとに中身固定の Attribute VOP（Bind と Add だけ、リクエストのコードは使いません）を作り、Blend Shapes（ウェイト `blend1`〜、保存時はすべて 0）にまとめ、スキンより前に置きます。各モーフをウェイト 1 にしたときに属性どおりになること（1e-5 m 以内）と、ウェイト 0 で形が動かないことを確かめ、結果にモーフ名・属性名・最大の差分・誤差を出します。

`parts[].morph_faces` には、モーフを1つずつ、2つずつ、全部同時にウェイト 1 で効かせたときに、面が裏返る・折れる・つぶれる組み合わせ（`bad`）が入ります。

`"morphs": {"from": {"job", "sha256"}}`（または読み込みフォルダの .bgeo の `{"file", "sha256"}`）と書くと、別の形状が持つ差分を部品に付けます。骨付きの GLB・FBX の部品に、骨の無い形で彫った差分を付けるときに使います。近い点から移すので（`shape_transfer` と同じ方法）、頂点の分かれ方や面の構成が違ってもかまいません。部品は4万点までで、部品の座標（移動・回転・拡大の前）で重なっている必要があります。どれだけ離れていたかは `parts[].morphs_from` に入ります。


#### 表示の組み合わせとルール（variants と rules）

`variants` は表示の組み合わせ（32個まで）です。各組み合わせは `id` と `show`（`"部品"` か、プリミティブの name 属性で選ぶ `"部品:名前"` のリスト）を持ちます。`rules`（64個まで）は、すべての組み合わせに上から順に1回ずつ当てはめます。`when` のどれかが見えていて、`unless` のどれも見えていなければ、`hide` を隠します（`when` が空なら常に隠します）。たとえば「上着を着たら腕を隠す。ただし袖なしのときは隠さない」は `{"hide": ["body:Arms"], "when": ["coat"], "unless": ["coat:Sleeveless"]}` と書けます。組み合わせごとに、最終的な部品の出力（スキン・モーフ込み）をまとめた非表示のオブジェクト `/obj/variant_<id>` を作り、面数が見えている部品から計算した数と一致するかを、保存前と開き直したあとの両方で確かめます。形状に無い名前は拒否します。`assembly_estimate` は、名前がすべてあると仮定したときの組み合わせの結果を返します。

#### ゲーム用の FBX・GLB 書き出し（export）

`"export": {"format": "fbx"}`（または `"glb"`、両方なら `"formats": ["fbx", "glb"]`）を付けると、開き直したシーンを ROP FBX で `artifacts/export/assembly.fbx`（ASCII）に書き出します。中身は次のとおりです。

- `/obj/Rig` の骨（末端の end effector は書きません）
- 見えている部品ごとに1つのメッシュ `part_<id>`。スキンのある部品は骨ごとの Cluster（ウェイト）付き、モーフのある部品はモーフごとのブレンドシェイプ（チャンネル名は `<モーフ名>_channel`）付きです。スキンの無い部品は動かないメッシュになります。
- 非表示のもの（キャプチャ用の調整オブジェクト、`/obj/variant_<id>`）は書きません。

`"split_names": true` にすると、部品を name 属性ごとに分けて `part_<id>__<名前>` のメッシュにします。ゲーム側で名前ごとにメッシュの表示・非表示を切り替えられます。name 属性の無い部品は1つのメッシュのままです。分けたメッシュには、そのメッシュで実際に動くモーフだけが付きます。

`variants` があると `artifacts/export/variants.json` も書きます。組み合わせごとに、見えるメッシュの名前を並べます。`split_names` が false のとき、名前の一部だけを隠す部品は1つのメッシュとして載り、隠す名前を `not_hideable_by_mesh` に書きます（メッシュ単位では隠せない、という意味です）。

書いた FBX は、Houdini に読み込まずにファイルの文字をそのまま読んで確かめます。

- 骨の数と名前、骨の位置（Cluster の TransformLink）
- メッシュごとの頂点数と位置（1e-5 以内）
- 点ごとのウェイト（1e-5 以内）
- ブレンドシェイプのチャンネル名と、点ごとのずれ（1e-5 以内）

ROP FBX は 1e-6 ほどより小さいずれを書かないので、それは許し、`dropped_points` と `largest_dropped` に数を書きます。親プロセスは、`export` フォルダのファイルが要求どおりで、ハッシュが報告と同じかを確かめます。サーバーを `BOUNDED_MCP_EXPORT_DIR` 付きで起動したときは、確かめたあと `<そのフォルダ>/<ジョブ ID>` にコピーし、`export.delivered_to` に場所を書きます。

`export.colliders` を付けると、揺れ骨の当たり判定に使う形を骨ごとに書き出します（64個まで）。形は `{"bone", "shape": "sphere", "radius", "center": [x, y, z]}` か `{"bone", "shape": "capsule", "radius", "start", "end"}` で、点は休止姿勢のワールド座標（m）です。骨は既存の骨でも足した骨でもかまいません。GLB では、その骨のノードの `extras.colliders` に骨のローカル座標へ直した形（`shape`・`radius`・`offset`・カプセルなら `tail`）を入れ、書いたあとで読み直して、ローカルの点を読んだ骨の行列でワールドへ戻すと要求の点に 1e-5 m 以内で戻ることを確かめます（`export.colliders.glb_max_error`）。どの形式でも `colliders.json`（骨・ワールドの点・GLB のローカルの点）を同じフォルダに書くので、FBX を使うエンジンはこれを読みます。どのエンジンの揺れ骨の形式に合わせるかは決めていないので、取り込み側で読み替えてください。リグに無い骨は断ります。Core 17.5.460 で、円柱の腕の骨に球、足した骨にカプセルを付けて書き出し、読み直しの差が 8e-16 であることを確かめました。

`export.attachments` を付けると、部品の表面に固定した取り付け点（武器や装飾を付ける位置）を、骨から見た位置と向きで書き出します（64個まで、骨は増やしません）。各点は `{"name", "part", "primitive", "barycentric": [a, b, c], "bone"}` と、任意の `corners`（その多角形の頂点番号 3 つ、既定 `[0, 1, 2]`）・`offset`（面の法線方向の m）です。`primitive` は、部品の `names`・`groups` で絞ったあとのジオメトリのプリミティブ番号です。位置は 3 つの角の重み付き平均（＋法線方向の offset）、向きは右手系で、Y が面の法線（Houdini の多角形の法線の側）、X が角 0 から角 1 への辺を法線に垂直にしたもの、Z = X × Y です。骨の向きは書いた GLB を読み直した関節の行列（`joint_axes` の選び方がそのまま効きます。FBX だけのときは Houdini の骨）で、`local` = 骨のワールドの逆 × 取り付け点のワールド です。`export/attachments.json` に、点ごとのワールドと骨ローカルの位置・四元数 `[x, y, z, w]`・行列、角の位置を書きます。三角形の中にあること、面からの距離が offset に等しいこと、行列式が +1、骨のワールド × ローカルがワールドに戻ること、読み直した GLB の関節の数がリグの骨の数のままであることを確かめます（応答の `export.attachments`）。

`export.hierarchy` を付けると、GLB の静的なメッシュごとに原点（回転の中心）と親を決められます（64個まで、GLB だけ）。留め具や粒のように、ゲーム側で別々に動かす部品に使います。各要素は `{"mesh"}` と、任意の `origin`（ワールドの m `[x, y, z]`、または外形の中心 `"center"`）・`rotate`（ワールドの度、X → Y → Z の順）・`parent`（別の静的メッシュ）または `parent_bone`（リグの骨）です。`mesh` と `parent` は `"部品 id"`、`split_names` のときは `"部品 id:名前"` で書きます。`origin`・`rotate` を省くと部品自身の位置と向きを使います。メッシュの見た目の位置は変わりません：頂点を新しい原点からの座標に書き直し、部品の `scale` は頂点に焼き込みます。書いた GLB を読み直して、親の名前、親から見たローカル変換、親子をたどって戻した全頂点のワールド位置を、要求と Houdini のシーンに比べます。応答の `export.glb.hierarchy.nodes` に、メッシュごとの `parent`・`origin_world`・`local`（位置と四元数）・`local_max_error`・`world_position_max_error` が入ります。スキン付きの部品（骨が動かす）とモーフ付きの部品は指定できず、親の循環や無い名前は断ります。

`export.accessories` を付けると、揺れる付属品を、独立した骨格を持つ GLB に分けて書き出せます（16個まで、GLB だけ）。`rig.add_chains` で足した骨の列を、付属品の骨格として使います。各要素は `{"id", "bone", "parts"}` と任意の `chains` です：`bone` は付ける先の本体の骨（列の親）、`parts` は付属品へ移すスキン付きの部品、`chains` は `add_chains` の番号（省くと、その骨から出る列すべて）です。

- `accessory_<id>.glb`：付ける先の骨の代わりになる根元の関節 `accessory_<id>_root`（原点、回転なし）と、選んだ列の骨だけを持ちます。座標は、書き出した本体のその骨から見たものです。ゲーム側で本体の骨の下に、ずらさずに置けば、シーンと同じ位置になります。読み直したファイルをその骨の下に置いて、全頂点と関節をシーンと比べます（`export.glb.accessories[]` の `scene_position_max_error`・`scene_joint_max_error`）。`test_pose` の骨がその付属品にあれば、曲げた形も Houdini と比べます。
- `assembly.glb`：残りの部品と、本体の骨だけを持ちます。関節の順番を `rig.skeleton` のファイルの順番に合わせ、読み直して、順番・親・休止位置をそのファイルと比べます。違えばジョブを止めます（`export.glb.body_skeleton`）。サーバー側でも、出来たファイルを読んでもう一度比べます。
- 休止の回転まで比べるのは、`rig.skeleton` が .glb で、`export.joint_axes` が `"skeleton"` か参照 GLB のときだけです。ほかの `joint_axes` は関節の回転を書き換えるので、比べた数（`rotations_compared`）は 0 になります。JSON の骨格は、親が先に来る順に並べ直した順番と比べます。.fbx の骨格の休止位置は、Houdini が読み込んだ値と比べます。
- 付属品の部品のウェイトは、付ける先の骨と自分の列だけに限ります。ほかの骨にあれば、骨の名前と点の数を示して断ります（`chain_weights` の `"from": "parent"` なら、この条件に合います）。`colliders`・`attachments`・`hierarchy` で、付属品に移した骨は使えません。FBX も一緒に書き出す場合、FBX には全部が1つに入ります。

`export.render` を付けると、書き出したファイルを読み直したあとで、組み立てたシーンを Mantra で1枚描き、`render.png` を書き出しフォルダに置きます。設定は sop_graph_job の `render` と同じ（カメラ・ライト・追加ライト3つまで・環境光・解像度 640×480 まで・サンプル 4 まで）で、エンジンは raytrace か pbrraytrace です。ターンテーブル・AOV・環境マップはここでは使えません。`pose` に最大16本の `{"bone", "rotate": [x, y, z]}`（度、休止の回転に足す）を書くと、その姿勢で描きます。書き出すファイルは休止姿勢のままで、描いたあとは骨を元に戻します。親プロセスは画像の大きさと、真っ黒でないことを確かめます。Core 17.5.460 で、円柱の腕の骨 b1 を z に 35° 回して描いた画像と休止の画像が違い、どちらのジョブの GLB も同じハッシュであること、リグに無い骨を断ることを確かめました。

`export.standalone_hip` を `true` にすると、1 つで開ける `standalone.hip` も書き出します。`artifacts/assembly.hip` は隣の `parts` フォルダーを読むので、HIP だけを渡すと部品が消えます。`standalone.hip` は部品の形状をロックしたノードとして中に持ち、骨・モーフ・材質は編集できるまま残します。`export.render` も付けると、カメラ・ライト・Mantra の設定も入ります。材質の PNG は HIP の中に入れられないので、隣に置いたまま一緒に渡してください。保存したあと、`parts` フォルダーの無い場所で開き直し、表示中のすべての部品が同じ形になることを比べます。部品ごとの材質・3 灯のライト・カメラを含む要求のひな形は、`usage_guide` の `{"topic": "assembly"}` が `look_template` として返します。

#### GLB（glTF 2.0 バイナリ）

Houdini 17.5 の glTF ROP は骨もモーフも書けないので、GLB はサーバーが自分で書きます（Python の標準ライブラリだけを使います）。`artifacts/export/assembly.glb` の中身は FBX と同じメッシュです。

- 骨は nodes の階層になります。skin に joints と inverseBindMatrices を書きます。根が1つなら `skin.skeleton` にします。
- 面は三角形に分けます。Houdini は表面を時計回りに巻くので、glTF の反時計回りに直します。
- 法線（N）と UV（uv）があれば書きます。点と角（vertex）の値ごとに1つの頂点にします。UV の v は glTF の向き（上が 0）に直します。
- スキンのある部品は JOINTS_0 / WEIGHTS_0 を持ちます。影響が5つ以上の点は大きい順に4つを残して合計 1 にし直し、そうした点の数（`trimmed_points`）と、捨てたウェイトの割合の最大（`largest_trimmed_share`）を書きます。
- モーフは POSITION の morph target になります。名前は `mesh.extras.targetNames` に入れます。
- `"morph_normals"`（GLB だけ）を付けると、モーフごとに NORMAL の差分も書きます（既定は false で、POSITION の差分だけです）。「ベースの NORMAL + 差分 = モーフ後の形の単位法線」になるようにします。Blend Shapes は P しか動かさないので、モーフ後の法線は、モーフの形のノードの後ろに一時的な Normal SOP を置いて、ベースの法線と同じ設定で計算し直します。組み立てたシーンはジオメトリのファイルから読み込むため、ベースの法線を作った Normal SOP とその設定は残っていません。そこで次のどちらかで決めます。
  - `true`: 設定（法線を付ける先：点か角、カスプ角、重みの付け方）を変えた Normal SOP でベースの法線を計算し直し、保存されているベースの法線と 1e-4 以内で一致する設定をすべて残します。残った設定がすべて同じモーフ後の法線を出すとき（1e-4 以内）はそれを使います。違うモーフ後の法線を出す設定が混ざるときは、設定を見分けられないので断ります。立方体や球のように角のある形や滑らかな形では、たいてい見分けられないので、次の書き方で設定を指定してください。
  - `{`add_normals_to`: `vertices` か `points`, `cusp_angle`: 0〜180, `weighting`: `angle`・`uniform`・`area`}`（省略したキーは Normal SOP の既定：`vertices`、60、`angle`）: その設定を使います。その設定で計算し直したベースの法線が、保存されているベースの法線と 1e-4 以内で一致しないときは断ります。
  - `"turn"`：ベースの法線を、面の向きの変化と同じだけ回します。ほかのツールで作った GLB・FBX の部品や、手で直した法線など、Normal SOP の設定では再現できない法線に使います。UV の切れ目で分かれた頂点は、同じ場所で同じ側を向くものをまとめて計算するので、切れ目が見えません。
  メッシュに法線が無いときも断ります。出力の頂点はベースと同じ (点, uv, uv2, 法線) で分けるので、1つの点の複製ごとに違う頂点法線を持てます。使った設定（または残った設定）と一致の差は報告の `export.glb.morph_normals` に、モーフごとの読み直しの差は `morphs[].normal_max_error` に書きます。
- スキンの無い部品は、オブジェクトの変換を持つ動かないメッシュです。
- 単位はメートル、Y が上です（Houdini と同じなので変換しません）。
- `uv2` 属性（2つ目の UV）があれば TEXCOORD_1 にします。

`"joint_axes"` で骨の向きを選べます（GLB だけに効きます）。

- `"bone"`（既定）：Houdini の骨の向きのままです（骨に沿って -Z）。FBX と同じです。
- `"world"`：骨の頭の位置だけを持ち、回転の無い骨にします。静止時に回転を持たない骨を前提にしたゲームのスケルトンに合わせやすくなります。
- `"skeleton"`：`rig.skeleton` の骨格ファイルにある回転を使います。骨ごとに `basis`・`rotation`・`matrix`（3×3、または 4×4 の左上）か `quaternion`（`[x, y, z, w]`）を書きます。3×3 が行で書かれているか列で書かれているかは、骨の向き（head から tail）から骨格全体でまとめて判定します。読み方（行か列）と、骨に沿う軸（±X・±Y・±Z）の組み合わせのうち、すべての骨で 60 度以内に沿い、もう一方の読み方より 0.2 以上よく合うものを選びます。決まらないとき、回転の無い骨があるとき、回転になっていないときは、`export.joint_axes` の場所と理由を付けて断ります。応答の `joint_axes_detail` に読み方（`read_as`）、骨に沿う軸（`along_bone`）、いちばん合わない骨の cos（`worst_alignment`）を書きます。
- `{"reference": {"file": "<読み込みフォルダの .glb>", "sha256": "..."}}`：既にある GLB の骨に合わせます。同じ名前の骨のワールドの回転をそのまま使い、骨格の根より上にあるノード（骨でない親、たとえば Armature）もその変換ごと引き継いで、メッシュをその下に置きます。名前が合わない骨（`unmatched_bones`、これらは `"bone"` の向きのまま）、参照にしか無い骨（`reference_only_joints`）、骨の位置の差の最大（`position_max_difference`）と 1e-4 を超えた骨（`bones_over_tolerance`）を `joint_axes_detail` に書きます。参照の位置は比べるだけで、骨の位置はこのシーンのものです。

どの向きでも、inverseBindMatrices は骨の静止時の行列の逆にするので、静止時にはどの点も動きません（骨の行列と inverseBindMatrices の積が単位行列であることを確かめます）。`rig.test_pose` があれば GLB でもポーズを確かめます。Houdini で骨を回したのと同じだけ、GLB ではその骨のローカルの回転だけを変え、子の骨は階層でついてきます。読み直した頂点・JOINTS_0・WEIGHTS_0・inverseBindMatrices でスキンをかけた位置を、Houdini の Bone Deform の結果と比べます（`test_pose.vertex_max_error`、影響を4つに減らした点が無ければ 1e-3 以内）。

GLB を書き出すと、`export/joint_axes.json` も書きます。関節ごとに、Houdini の骨の向き（`houdini_bone`）、GLB から読み直した関節の向き（`joint`）、その差の行列 `rest_delta`（関節 = 骨 × D）とその角度、親の関節から見た静止時の回転（`joint_local_rest`）、head の位置が入ります。行列はすべて 3 行 3 列で、列ベクトルの決まり（各列がワールドでのローカル X・Y・Z 軸、右手系、Y が上、メートル）です。Houdini の骨は自分の -Z の向きに伸びます。応答の `glb.rest_deltas` に、この決まりの説明、関節の数、差が単位行列の関節の数、いちばん大きい角度とその上位 8 本が入ります。

#### マテリアル

`"materials"` と `"material_assign"` を一緒に付けると、部品にマテリアルを付けて書き出します。

- `materials`：最大 32 個。`name`（英字で始まる英数字と `_`、32 字まで。`default` は使えません）、`base_color`（リニアの RGB、既定 0.8）、`opacity`（既定 1）、`roughness`（既定 0.5）、`metallic`（既定 0）、`emission`（RGB、既定 0）と `emission_intensity`（既定 1）、`double_sided`（既定 false、GLB だけ）、`base_color_texture`・`emission_texture`（読み込みフォルダの PNG、`{"file", "sha256"}`）。開き直したシーンの `/mat/<name>` に Principled Shader 2.0 として作り、PNG は書き出しフォルダにコピーします。
- `material_assign`：最大 64 個の `{"part", "material", "names"?}`。`names` が無ければ部品全体に、あればその name 属性の値を持つプリミティブにだけ付けます（Material SOP）。後の項目が勝ちます。部品に無い名前は断ります。
- `"vertex_colors"`：`true` で、`Cd` と `Alpha` を GLB の頂点色（`COLOR_0`、線形）に書きます。既定は `false` です。表示側は材質の色に頂点色を掛けるので、`Cd` をマスクに使っているときは付けません。`false` のときに `Cd` があれば、応答のそのメッシュに `vertex_colors_left_out` が付きます。GLB を部品として読むときは、頂点色が `Cd`（と `Alpha`）になります。`character_rig` と `character_swap` は、頂点色を持つ部品の色をそのまま残します。
- `"textures"`：GLB のテクスチャを `"embed"`（既定、GLB の中に PNG を入れる）か `"file"`（GLB の隣の PNG を `uri` で指す）にします。応答の `glb.textures` にどちらにしたかを書きます。

GLB は、プリミティブの `shop_materialpath`（無ければ `material`）属性ごとに、メッシュの中を primitive に分けます（頂点は共有します）。要求で付けたものだけでなく、部品が元から持っているマテリアルの割り当ても同じように扱います。Principled Shader 2.0（またはそれを `shader` という名前で持つ Material Builder）を pbrMetallicRoughness に写します。

- base color と opacity（1 未満なら alphaMode BLEND）、roughness、metallic、emission の色×強さ、base color と emission の PNG
- glTF の基本の決まりで持てない値は、マテリアルごとに `unmapped` に書きます（coat、sheen、transparency、roughness・metallic・opacity のテクスチャ、バンプ・法線マップ、1 を超える emission（1 に切り詰め）、点の色を掛ける設定、書き出しフォルダの PNG でないテクスチャ）。
- マテリアルの無いプリミティブは `default` マテリアル（灰色）にまとめます。マテリアルが1つも無いときも `default` を1つ書きます。
- 要求したマテリアルは、使われなくても要求の順に先頭から並べます。

FBX は ROP FBX が同じマテリアルを Phong として書きます（拡散色、発光、不透明度、テクスチャのファイル名）。roughness と metallic は FBX には入りません。応答の `fbx.materials` に、FBX に入ったマテリアルとテクスチャのファイル名を書きます。

#### メッシュの名前

`"mesh_names"` が `"part"`（既定）なら `part_<id>`・`part_<id>__<名前>` です。`"name"` なら、`split_names` のときは name 属性の値そのもの、そうでなければ部品の ID をメッシュ名にします。ほかのメッシュや骨と同じ名前になるとき、Houdini のノード名に使えない名前のときは、どの部品のどの名前かを付けて断ります。

書いた GLB は自前の読み取りで開き直し、glTF 2.0 の決まり（チャンクと 4 バイト境界、bufferView と accessor の範囲、POSITION の min/max、インデックスと骨番号の範囲、ウェイトの合計 1、targetNames の数、primitive の頂点の共有、マテリアル・テクスチャ・画像の参照先、埋め込み PNG）を確かめます。そのうえで、ポリゴンの角ごとの位置、法線、UV と TEXCOORD_1、primitive ごとのマテリアルと三角形の数、ウェイト、モーフのずれ、骨と親ノードの行列、inverseBindMatrices をシーンと比べます。親プロセスも GLB をもう一度読んで、同じ決まりとメッシュの名前を確かめます。`variants.json` の `files` には書いたファイル（FBX と GLB）を並べます。メッシュ名は両方で同じです。
### コードを書かずに属性を作る（attrib_vop、Attribute VOP）

`attrib_vop` ノードは Attribute VOP です。中のネットワークを `params.vop` に書きます。VEX のコードは使わないので、承認は要りません。

- `run_over`：`point`（既定）・`primitive`・`vertex`・`detail`
- `vop.nodes`：最大24個。`id`、`type`、`params` を持ちます。使える種類は35種です（`vop_catalog_parms_175.json` に Houdini 17.5.460 から読み取った入出力名とパラメータがあります）。
  - 四則演算・最小・最大（`add` など、入力は `input1` から順に最大4つ）
  - 数学（`abs`・`clamp`・`fit`・`mix`・`pow`・`floor`・`smooth` など）
  - ベクトル（`length`・`normalize`・`dot`・`cross`・`distance`・`floattovec`・`vectofloat`）
  - ノイズ（`turbnoise`・`aanoise`・`unifiednoise`・`curlnoise`・`random`）
  - 色（`hsvtorgb`・`rgbtohsv`・`luminance`）
  - 条件（`compare`・`twoway`）
  - 定数（`constant`）
  - 属性の読み取り（`bind`、`parmname` に属性名を書きます。出力の名前は属性名と同じです）
- パラメータは Houdini の名前で書きます。値は数値、0/1、メニューの値のどれかです。`signature` はつないだ型に合わせて Houdini が決めるので書けません。ファイルやシェーダーのパスなど、自由な文字列のパラメータも書けません。
- `vop.connections`：`{src, output, dst, input}` で、出力と入力を名前でつなぎます。
  - `src` は `globals`（`P`・`Cd`・`N`・`ptnum` など）か、前に書いたノードです。
  - `dst` は後に書いたノードか、`output`（`P`・`Cd`・`N`・`v`・`force`）です。
  - どのノードも何かにつながり、`output` に何か1つはつながっている必要があります。

ワーカーは中のノードを決まった名前で作ります。HIP を開き直したあと、ノードの種類、パラメータ、つながりが依頼と同じか、コンパイラの設定が既定のままかを確かめます。コンパイルや cook に失敗したら、Houdini のエラーをそのまま返します。

Core 17.5.460 で次のジョブを確かめました（どれも約4秒）。
- グリッドの P をノイズで上下に動かす
- 球と箱を高さで色分けする（面ごと・点ごと）
- `attribcreate` で作った `heat` を `bind` で読んで色にする

### シェーダーを VOP で組む（materials の vop、Material Builder）

`materials` の各項目に `vop` を書くと、そのマテリアルは Material Builder になります。中には Principled Shader VOP（`principled`）が1つ入ります。

- Principled の値は、これまでと同じ項目（`base_color`・`roughness` など）で決まります。
- `vop` のノードとつなぎ方は `attrib_vop` と同じ書き方です。ほかに次のものを使えます。
  - `globals`：サーフェスの Global Variables（`P`・`N`・`I`・`s`・`t` など）
  - `output`：Principled の入力のうち、次のものを動かせます。`basecolor`・`rough`・`metallic`・`reflect`・`coat`・`coatrough`・`sheen`・`transparency`・`opac`・`emitcolor`・`emitint`・`ior`・`aniso` など
  - `texture`（Texture VOP）：`params.texture` に `textures` ブロックの出力 id を書くと、そのジョブの PNG を読みます。ほかの画像ファイルは読めません。`uv` には `bind`（`parmname: "uv"`）をつなぎます。

HIP を開き直したあと、Material Builder の中身（SideFX が作る5つのノード、Principled、依頼したノード）、値、つながりが依頼どおりかを確かめます。

Core 17.5.460 で、Mantra のレンダーまで確かめました（どちらも約21秒）。
- 球の色と粗さをノイズで変える
- COP で作ったテクスチャに赤みを掛ける

### Principled 以外の標準マテリアル（materials の kind）

`materials` の項目に `kind` と `params` を書くと、Principled 以外の /mat の標準シェーダーを使えます。

| kind | 作られるもの |
| --- | --- |
| `classic` | Classic Shader |
| `toon` | Toon Color Shader |
| `glass` | Material Builder の中の Glass Shader Core |
| `carpaint` | Material Builder の中の Car Paint Shader Core |
| `brushedmetal` | Material Builder の中の Brushed Metal Shader Core |

Material Builder の中では、コアの layer を Compute Lighting に通してサーフェス出力につなぎます。

`params` には Houdini 17.5 のパラメータ名で値を書きます（例：`diff_color`、`spec_rough`、`colorhigh`、`ior`、`refrcolor`、`basecolor`）。

- 値は数値、0/1、メニューの値のどれかです。名前と型は `mat_parms_175.json` にあります。
- テクスチャのパラメータ（名前が `Texture` や `_texture` で終わるもの）には、`textures` ブロックの出力 id だけを書けます。そのジョブの PNG を読みます。
- ほかの文字列パラメータ（シェーダーのファイル、反射モデル名など）は書けません。

HIP を開き直したあと、値と Material Builder の中身・つながりを確かめます。

Core 17.5.460 で、5種すべてを球に付けて Mantra でレンダーしました（約9〜19秒）。Classic はジョブのテクスチャを使う場合も確かめました。

### Null オブジェクトとスポットライト

- `scene.objects` で `source` を省くか空にすると、Null オブジェクトになります。形はなく、トランスフォームだけを持ちます。後に書いたオブジェクトの `parent` にすれば、まとめて動かしたり回したりできます。マテリアルは付けられません。
- `render.light`・`extra_lights` の `type` に `spot` を書けるようになりました。`cone_angle`（1〜170度、既定45度）で円錐の広さを決めます。

Core 17.5.460 で確かめた内容は次のとおりです（約13秒）。
- Null で90度回した親の下に箱を置くと、ワールド座標で正しい位置に来ました。
- スポットライトの角度を30度から120度に広げると、画面の平均の明るさが 0.055 から 0.176 に上がりました。

### 値を振って書き出す・レンダーする（wedge、最小限の TOP）

`wedge` で、ジョブのノードの小数のパラメータ1つを `start` から `end` まで等間隔に振り、2〜6通りの結果を作れます。

- `node`・`parm`：振るノードとパラメータ（`sizey`・`strength` など、ジョブが値を決めている小数のパラメータ）
- `start`・`end`・`count`：最初の値・最後の値・通り数（2〜6）
- `render`：`true` にすると、ジョブの `render` と同じカメラ・解像度・サンプル数で、通りごとに PNG もレンダーします（`render` ブロックが必要です）。
- `max_processes`：同時に動かす Houdini の数（1 か 2、既定は 1）

ワーカーは `/obj/job_tasks` に TOP ネットワークを作り、HIP に保存します。中身は次の固定の4種類だけです。シェル・Python・ファイル操作の TOP は使いません。
- Wedge（値をパラメータに書き込む）
- ROP Geometry（ジョブの出力を `$HIP/wedge/geo_<番号>.bgeo.sc` に書き出す）
- ROP Mantra（`$HIP/wedge/render_<番号>.png` にレンダーする）
- Wait for All（集める）

HIP を開き直して設定を確かめてから TOP を実行します。PDG の作業フォルダはジョブのフォルダ（artifacts の外）です。書き出したジオメトリは、同じ値にしたときの出力ノードと点の数・面の数・大きさを比べます。比べたあと、パラメータは元の値に戻します。PNG は親プロセスが解像度を確かめます。TOP を含むジョブの時間上限は240秒です。

Core 17.5.460 で次の時間を測りました。
- 箱の高さを3通りに振る：約17秒
- Twist の強さを4通りに振り、レンダーも同時に2つずつ行う：約48秒

ジョブが Labs や自分の HDA を使っている場合、TOP が別に起動する Houdini では読み込まれないため、それらを振ることはまだできません。

### ファイルに書き出す（exports）

`exports` で、ジョブのポリゴンのノードを最大4つのファイルに書き出せます。

- `name`：ファイル名（拡張子なし）です。
- `node`：書き出すノードです。
- `format`：形式です。`bgeo.sc`・`obj`・`ply`・`stl` は ROP Geometry で `frame` の1フレームを書き出します。`abc` は ROP Alembic で `frames`（[開始, 終了]）の範囲を書き出します。`fbx` は ROP FBX で `frame` の1フレームを書き出します（ノードを Object Merge で取り込む隠しオブジェクト `export_<name>_src` を作って、それを書き出します）。

書き出し用のドライバーは `/out` に作られ、保存した HIP に入ります。HIP を開き直したあと、設定が変わっていないことを確かめてからドライバーを実行します。書き出したファイルは読み直して、元のノードと点の数・面の数・大きさを比べます。STL は三角形だけになるので、大きさだけを比べます。Alembic は最初と最後のフレームで比べます。

ファイルは `artifacts/exports` に置かれます。サーバーを起動するときに `BOUNDED_MCP_EXPORT_DIR` を指定していると、確認が済んだファイルをそのフォルダの中の新しいジョブ番号のフォルダにコピーします。既存のファイルを上書きすることはありません。

Core 17.5.460 で次の動きを確認しました。
- 4形式を一度に書き出す
- 式で動かしたノードを24フレームの Alembic にする
- レンダーと一緒に書き出す
- 書き出し用フォルダにコピーする

### 骨とスキンを付けて FBX に書き出す（rig）

`rig` を付けると、ジョブのポリゴンのノード1つに骨を入れ、ウェイトを自動で付けて、スキン付きの FBX を `artifacts/rig/<name>.fbx` に書き出します。ゲームエンジンなどに持っていける形です。

- `name`：ファイル名（拡張子なし、既定 `rig`）
- `bones`：骨の木構造（64本まで）。各骨は `id`、ワールド座標の `head`（付け根）と `tail`（先端）、`parent`（先に書いた骨の `id`）を持ちます。最初の骨が根で、`parent` を持ちません。根は1つだけです。長さ 0.001 未満の骨は受け付けません。
- `skin`：`node` に骨を入れるポリゴンのノード、`max_influences` に1点あたりの骨の数の上限（1〜4、既定2）、`dropoff` にウェイトの減衰（0.1〜10、既定1）を指定します。
  `node` の代わりに `parts` を書くと、部位ごとに動かす骨を絞れます。`parts` は `{"node": ..., "bones": [...]}` の並び（16個まで）で、各ノードの点はそこに書いた骨だけでウェイトが付きます（例：服の胴は腰と背骨だけ、袖は腕の骨だけ）。照合でも、各点のウェイトがその部位の骨だけであることを確かめます。
  `meshes` に `"parts"` を書くと、部位ごとに別のスキン付きメッシュ（オブジェクト名は部位のノードの id）にして FBX に書き出します。既定の `"one"` はすべての部位を1つのメッシュ `skin` にまとめます。体と装備を部位に分けておくと、ゲーム側でメッシュごとに表示を切り替えられ、`assembly_job` に読み込んだときもメッシュの名前が name の値になります（`"部品:ノードid"` で表示を選べます）。部位のノードの id は骨の id や `skin` と同じにできません。読み直しでは、メッシュの名前と数が要求どおりかを確かめ、点の並びをメッシュの順に合わせてウェイトと形を比べます。

ワーカーは `/obj/job_rig` に骨を作ります。スキンは Object Merge でノードを読み込み、Capture Proximity でウェイトを付け、Bone Deform で動かします。FBX は `/out` の ROP FBX で書き出します。これらは保存した HIP に入ります。HIP を開き直したあと、次を確かめます。

- 骨の付け根と先端、親子、各ノードの設定が要求どおりであること
- 全ての点にウェイトがあり、合計が1で、上限の数以内であること
- 骨を動かさない状態では、Bone Deform が形を動かさないこと

続けて FBX を書き出し、読み込み直して次を確かめます。

- 関節の位置が各骨の付け根と一致すること
- 点ごとのウェイトが一致すること（差 0.001 以内）
- 骨を動かさない状態の形が一致すること
- ウェイトを持つ最後の骨を付け根のまわりに30度回したとき、Houdini 側と FBX 側で同じように形が曲がること

FBX は関節の位置を持ちますが、骨の長さは持ちません。子が2本以上ある骨の先端は、読み込む側の解釈によって変わります。応答の `rig` に、骨の数、ウェイトを持つ骨の数、点数、ウェイトの最大差、回した骨と動いた点の数、ファイルのバイト数と SHA-256 が入ります。

Core 17.5.460 で、まっすぐな3本の骨（腕のような円柱）と、枝分かれする3本の骨（`hip_bgeo_glb` と組み合わせ）の両方を確認しました。

### 自分の HDA を使う（hda_library_job と user_hda）

自分で作った SOP の HDA（.hda・.otl）を、決めたフォルダから読み込んで使えます。フォルダはサーバーを起動するときに環境変数 `BOUNDED_MCP_HDA_DIR` で指定します。AI からフォルダやファイルの場所を指定することはできません。

1. `hda_library_job`（引数なし）でフォルダを調べます。HDA ごとに、名前、入力の数、AI が変えてよいパラメータ（Float・Int・Toggle・Menu、範囲とメニューの選択肢つき）、`needs_approval` とその理由が返ります。
2. `sop_graph_job` のノードとして `user_hda0`・`user_hda1`・`user_hda2`（つなぐ入力の数で選ぶ）を置き、`asset` に HDA の名前、`parms` に値、`max_points` に点数の上限を書きます。値は一覧の範囲内だけ受け付けます。実際の点数が `max_points` を超えるとジョブが止まります。

中に次のものを含む HDA は、使う前に MCP の利用者の承認が必要です。
- Python（Python モジュール、イベントスクリプト、Python の式、Python ノード）
- パラメータのコールバック、メニューのスクリプト
- コマンドを動かす HScript 関数（`system` など）、VEX の `pcwrite`
- ファイルの参照

承認の仕方は VEX と同じです。サーバーを `BOUNDED_MCP_HDA_AUTO_APPROVE=1` で起動すると、承認なしで使えます。インストール時のスクリプトや Python モジュールを持つ HDA は、調べるときにもインストールせず、中身を見ずに「承認が必要」とします。ボタンを押す操作はまだありません。

調べた結果は、サーバーのフォルダの `hda_manifest.json` に保存されます。ジョブのたびにファイルのハッシュを確かめるので、HDA を作り直したら `hda_library_job` をもう一度実行してください。Core 17.5.460 で、テスト用の HDA を調べる、置く、Subdivide につなぐ、範囲外の値を断る、点数の上限で止める、Python を含む HDA を見分ける、の動きを確認しました。

### 自分の HIP を開いて中身を見る（list_hip_files と hip_inspect_job）

自分で保存した .hip ファイルを、決めたフォルダから読み込めます。フォルダはサーバーを起動するときに環境変数 `BOUNDED_MCP_HIP_DIR` で指定します。AI からフォルダや場所は指定できず、そのフォルダの中のファイル名だけを選べます。元のファイルは変更しません。

1. `list_hip_files`（引数なし）でフォルダの .hip を一覧にします。Houdini は起動しません。各ファイルを開かずに中身（.hip は cpio 形式のテキスト）を調べ、`needs_approval` とその理由を返します。
2. `hip_inspect_job` に `file`（一覧のファイル名）を渡すと、新しい Core ジョブがファイルをジョブのフォルダにコピーし、そのコピーを開いて報告します。何も調理（cook）しません。
   ノードごとのパス、種類、入力、表示・レンダー・バイパス・ロックのフラグ、既定値から変わっているパラメータ（エクスプレッションは式のまま、文字列は展開しないまま）と、fps、フレーム範囲、カメラ、ライトが返ります。ロックされた HDA の中身は含めません。

次のものを含む HIP は、ユーザーがそのファイル（SHA-256 で特定）を承認したときだけ開きます。承認は VEX と同じ確認画面か、サーバー起動時の `BOUNDED_MCP_HIP_AUTO_APPROVE=1` です。ワーカーはコピーをもう一度調べ、承認したハッシュと違えば開きません。

- `session_module`：hou.session のコード
- `startup_commands`：Houdini が自分で書く行以外の、読み込み時に実行される HScript（.start、.variables、.application、.cwd）
- `hscript_aliases`・`take_commands`・`take_overrides`：既定以外のエイリアスやテイク
- `asset_libraries`・`embedded_assets`・`asset_definitions`：外部や埋め込みの HDA
- `custom_functions`：独自の HScript 関数
- `python_node`・`command_node`・`python_expression`・`python_callbacks`：Python のノード、エクスプレッション、コールバック、シェル実行ノード
- `command_functions`：system() や run() などコマンドを実行する HScript 関数
- `unknown_section`：知らない部分

ROP の前後スクリプトは、読み取りでは実行されません。
Core 17.5.460 で、素の HIP、Python エクスプレッション、Python SOP、hou.session、system()、埋め込み HDA、Python コールバック、プリレンダースクリプト付きの Mantra ROP の HIP を作り、見分けと読み込みを確認しました。

### 自分の HIP のパラメータを変えて保存・レンダーする（hip_edit_job）

`hip_edit_job` は、HIP フォルダの .hip のコピーを開き、最大 32 個のパラメータを変えて `artifacts/edited.hip` に保存します。元のファイルは書き換えません。保存したファイルを開き直して、変えた値がそのまま入っていることを確かめます。

- `edits`：`node`（`hip_inspect_job` が返すパス）、`parm`（パラメータ名。`t` のような組は値をリストで、`tx` のような 1 成分は数値で）、`value`。
- 変えられるのは Float・Int・Toggle・Menu だけです。ロック中のもの、キーフレームやエクスプレッションやリファレンスで動いているもの、ロックされた HDA の中のノードは変えられません。
- 数値は、パラメータの厳密な上下限の内側で、画面のスライダー範囲の近く（Float は範囲の幅の 100 倍まで、Int は 2 倍まで外側）に限ります。大きすぎる調理を頼めないようにするためです。メニューは選択肢の名前で指定します。
- 断った場合は、何も保存せずに理由（範囲、式つきなど）を返します。

`render`（任意）を付けると、指定したカメラ（`camera`）とフレームで Mantra の PNG（`artifacts/render.png`、640×480 まで、サンプル 1〜4）を出します。シーンにある ROP は使わず新しいドライバーで描くので、ROP の前後スクリプトは動きません。調理するとファイルを書き出すノード（書き出しモードの File ノード、pcwrite）があるときは、レンダーだけ断って `render_error` に理由を書きます。シーンが参照する読み込み用のファイルは読まれます。承認の決まりは `hip_inspect_job` と同じです。

Core 17.5.460 で、移動（t）、メニュー（Sphere の type）、Mountain の高さ、ライトの強さを変えて保存し、開き直しの確認と 160×120 のレンダーまで通ることを確かめました（約 13 秒）。範囲外の値と Python 式つきのパラメータは理由つきで断り、書き出しモードの File SOP があるシーンは保存だけしてレンダーを断りました。

### 自分の HIP のリグに骨の列を足す（hip_rig_job）

`hip_rig_job` は、HIP フォルダの .hip のコピーを開き、今あるリグに骨の列を足して、選んだ点だけのウェイトを書き換え、`artifacts/edited.hip` に保存します。元のファイルは変えません。安全チェックと承認の決まりは `hip_inspect_job` と同じです。

- `capture`：キャプチャのウェイトを出している SOP のパス（Bone Deform の直前）。`rig`：骨が並んでいるネットワークのパス。どちらも `hip_inspect_job` で調べられます
- `chains`：`{"parent": 今ある骨などの名前, "bones": [{"name", "head", "tail"}]}`。位置はキャプチャしたときの姿勢での、ワールドの座標です
- `weights`：`group`（点か面のグループ）か `names`（面の name の値）で選んだ範囲。`chains`・`root_blend`・`from`・`radius`・`max_influences` は `assembly_job` の `rig.chain_weights` と同じ意味です
- `frame`（任意）：リグがキャプチャしたときの姿勢になっているフレーム

指定したキャプチャ SOP のすぐ後ろに、決まった SOP をいくつか入れます。新しいウェイトは、固定した（ハードロックした）ノード `mcp_chain_weights` から範囲の点だけにコピーします。このため、元のキャプチャのノードはそのまま使え、範囲の外の点のウェイトは元のノードの結果のままです。キャプチャの骨の一覧そのものを上流で変えたときは、このジョブをもう一度実行してください。

保存の前と、保存したファイルを開き直したあとに、次を確かめます。違っていれば失敗にします。

- 今あるオブジェクトの親とワールドの位置・向きが変わっていない
- 元のキャプチャ SOP のウェイトと、範囲の外の点の（骨、重み）の組が、ビット単位で同じ
- キャプチャの姿勢で、スキンが動かない
- 足した列の最初の骨を回すと、範囲の点だけが動く（`checks.probes`）

元のキャプチャ SOP をパスで直接読んでいるノードは付け替えないので、`still_refer_to_the_old_capture` に並べます。ロックされた HDA の中、キャプチャの姿勢になっていないリグ、調理するとファイルを書くノードがあるシーンは断ります。

#### .hiplc（Houdini Indie のファイル）

`list_hip_files`・`hip_inspect_job`・`hip_edit_job`・`hip_rig_job` は .hiplc も扱えます。安全チェックと承認の決まりは .hip と同じです。.hipnc は対象外です。
.hiplc を開いたワーカーは Houdini の決まりで Indie に切り替わるので、編集結果は `artifacts/edited.hiplc` として .hiplc のまま保存されます（.hip には変換できません）。

Core 17.5.460 で .hiplc を開き、移動を変えて edited.hiplc に保存し、開き直しの確認と 160×120 のレンダーまで通ることを確かめました（約 48 秒）。

GUI で保存したシーンに入る画面レイアウトの行と、自動保存の `autosave on` だけなら、承認なしで開けます。
それ以外のコマンドや、他の HDA ライブラリへの参照があるときは承認を求めます。

### ノードをまとめて HDA にする（make_hda）

`make_hda` で、ジョブのノードの一部をまとめて新しい SOP の HDA にし、`artifacts/hda/<name>.hda` に保存できます。

- `name`：HDA の名前です。小文字で始まる3〜32文字にします。
- `label`：表示名です。
- `nodes`：まとめるノードの id を並べます。
- `output`：HDA の出力にするノードです。
- `promote`：HDA の外に出すパラメータです。中のノードの数値パラメータ（`sizey`、`strength` など）を、名前と範囲をつけて外に出します。必須のキーは `node`・`parm`・`name`・`min`・`max` で、`label` は省けます。例：`{"node": "b", "parm": "sizey", "name": "height", "min": 0.1, "max": 10}`

`promote` の1項目に誤りがあると、`make_hda.promote[2].parm` のように項目とキーの位置を返します。足りないキー、知らないキー、そのノードで使えるパラメータの一覧（`allowed`）と、そのジョブで実際に通る項目の例（`example`）も付きます。Houdini は起動しません。

まとめたノードに外のノードからつながっていた線は、HDA の入力（4本まで、グラフの順）になります。外に出したパラメータの初期値はジョブの値です。中のパラメータには `ch("../<名前>")` が入るので、HDA を使う側で値を変えると中のノードが動きます。

ジョブのネットワーク自体は変えません。ノードを別の場所にコピーして HDA を作ります。保存した HIP を開き直したあと、作った HDA をインストールし、同じ入力で調理して、元の出力ノードと点の数・面の数・大きさが同じかを確かめます。次に、外に出したパラメータを1つずつ範囲内の別の値に変え、元のノードにも同じ値を入れて両方を調理し、点の数・面の数・全点の位置を比べます。違えばジョブは失敗します。結果は `make_hda.changed_value_checks` に、試した値（`value`）、最大の差（`max_difference`）、出力が変わったか（`output_changed`）で入ります。`output_changed` が `false` のパラメータは、出力に効いていません。確認は約10秒までで、残りは `checked: false` と理由を返します。作った HDA を `BOUNDED_MCP_HDA_DIR` のフォルダに置けば、`hda_library_job` で調べて `user_hda` として使えます。

Core 17.5.460 で次の3つを確認しました。
- 箱1つの高さを外に出す。HDA 側で 5 にすると高さが 5 になります。
- Copy to Points と Twist をまとめて2入力の HDA にする（OBJ 出力あり・なし）。
- スペアパラメータの参照を持つノードをまとめる。

### 右クリック相当の操作とチャンネル（node_ops）

Houdini のパラメータやノードの右クリックメニューでよく使う操作を、`node_ops` でジョブのノードに対して行えます。

- `spare_parms`：ノードにスペアパラメータ（float・int・toggle、名前は小文字、値と範囲つき）を追加します。
- `references`：チャンネルのリレーティブリファレンスを貼ります。参照先が同じノードなら `ch("width")`、別のノードなら `ch("../a/width")` が入ります。
- `expressions`：パラメータに HScript Expression を書きます（300文字まで）。VEX と同じく、MCP の利用者が式を読んで承認してから実行されます。サーバーを `BOUNDED_MCP_HSCRIPT_AUTO_APPROVE=1` で起動すると承認なしで使えます（AI からは切り替えられません）。コマンドや Python を動かす関数（`system` `run` `execute` `pythonexprs` など）、別の文字列を式として評価する `eval`、ファイルを探す `findfile` とバッククォートは承認があっても受け付けません。
- `keys`：「キーを打つ」。パラメータの今の値を指定フレームにキーにします。
- `bypass`・`lock`：ノードのバイパスとハードロック（その時点のジオメトリをHIPに保存）です。バイパスは、入力が同じ種類のジオメトリで、入力の点数見積もりがそのノード以下のときだけ使えます。

対象にできるのは、ジョブがそのノードに設定している数値パラメータの成分（`sizex`、`tx`、`divs` など）と、そのノードのスペアパラメータです。参照や式で動かすパラメータも、ジョブの実行時には要求した値（スペアなら `value`）と同じ値になっている必要があります。こうして範囲と点数の見積もりを守ったまま、保存したHIPでは元のチャンネルを変えると連動したパラメータが一緒に変わります。保存したHIPを開き直し、スペアパラメータ、式の文字列、キー、フラグ、各値が要求どおりかを確かめます。Core 17.5.460 で例の [example_node_ops.json](example_node_ops.json) を動かし、式の値が要求と違うとジョブが止まることも確認しました。ジョブは毎回新しいシーンを作るので、パラメータの「削除」は、追加しないことで表せます。

### アニメーション（animation）

`scene` のオブジェクトの位置・回転・スケール（`tx` `ty` `tz` `rx` `ry` `rz` `sx` `sy` `sz`）を、キーフレームか CHOP で動かせます。24fps、フレームは1〜240で、`frame_range`（既定 [1, 48]）と、レンダーするフレーム `render_frame`（既定は開始フレーム）を指定します。

- `keys`：チャンネルごとに `{frame, value}` を32個まで。補間は `constant`・`linear`・`bezier`（既定）・`ease`・`easein`・`easeout` から選びます。式は書けません。
- `chops`：`/ch/job_motion` に CHOP のネットワークを作ります（24ノードまで）。`chop_wave`（形は sin・tri・square・ramp・pulse・normal・const、値は amplitude ×（波 + offset））と `chop_noise` が、動かすオブジェクトとチャンネルを名指しして値を作ります。`chop_lag`・`chop_filter`・`chop_spring`・`chop_limit`・`chop_shift`・`chop_math`（倍率と足し算）、`chop_cycle`（前後に繰り返す、mirror で折り返し）、`chop_slope`（速度・加速度）、`chop_area`（積分）、`chop_envelope`（振れ幅の包絡線）、`chop_trigger`（しきい値を超えたらアタック・ディケイ・サステイン・リリースの形を出す）はその値を加工し、`chop_combine`（足す・引く・掛ける・平均・最小・最大、名前は入力0のもの）と `chop_merge`（別々のチャンネルをまとめる）は2つをつなぎます。`exports` に挙げたノードのチャンネルがオブジェクトに流し込まれます。`chop_export`（Export CHOP）は、入力の1チャンネルを名前に関係なく、指定したオブジェクトの tx〜sz の1つへ流し込みます。最後のノードとして `exports` に入れて使います。

1つのチャンネルはキーか CHOP のどちらか一方でしか動かせません。保存したHIPを開き直し、キーの値と補間、CHOPの値・接続・エクスポートの印が要求どおりで、範囲内の数フレームで評価した値が保存前と同じことを確かめ、その値を結果に入れます。Core 17.5.460 で補間6種と CHOP 10種すべてを動かし、`render_frame` を変えるとレンダー画像が変わることを確認しました。例は [example_animation.json](example_animation.json) です。

### 付属品を曲面に沿わせる（surface_fit）

`surface_fit` ノードは、輪・帯・鎖などの付属品（入力0）を、体などの曲面（入力1）に沿わせます。入力2はガイド列で、付属品の断面の中心を通る1本の折れ線か閉じた多角形です（`circle`・`curve`・`resample` など、256点まで）。付属品の各点は、ガイドに沿った位置（断面）ごとにまとめて、断面の形を保ったまま（移動と回転だけで）曲面の上へ移します。変わるのは断面どうしの間隔だけです。

- 取り付け点：`origin`（ワールドの m）と `orient`（単位四元数 `[x, y, z, w]`）。`assembly_job` の `export/attachments.json` の `world.position`・`world.quaternion` をそのまま使えます。`space` が `attachment`（既定）なら、付属品とガイドは取り付け点の座標系で作ったものとして置き、`world` なら置き済みとして扱います。
- `method`：`around`（既定）は、取り付け点を通る `axis`（既定 y）の軸からガイドの点へ向かう線が最初に当たる面を使います（腕輪・ベルト・首輪。軸は体の中を通す）。`nearest` は一番近い面を使い、取り付け点の Y を付属品の上側とします（面に載せる帯）。
- `clearance`（m、既定 0.002）：面と、断面の一番低い所とのすき間。`max_distance`（m、既定 1）以内に面が無いガイドの点があれば止めます。`smooth_normals`（0〜20、既定 2）は、粗い面で断面がねじれないよう、面の法線をガイドに沿ってならす回数です。
- `follow_skin: 1`：曲面の `boneCapture` を、断面ごとに1組のウェイトとして付属品へ写します。あとで `assembly_job` のスキン付き部品にすると、断面が形を保ったまま肌と一緒に動きます。
- 法線は消すので、あとに `normal` をつなぎます。

結果の `surface_fits` に、すき間の範囲（`gap_min`・`gap_max`・`gap_mean`）、ガイドの点ごとのすき間と曲面の位置（`sections`、`surface_local` は取り付け点の座標系で読んだ断面）、`contact_distance`（既定 0.001 m）以下の接触箇所（`contacts`：ガイドの範囲、一番近い所のすき間・位置・面の番号）、めり込んだ点の数と深さ（`penetrating_samples`・`deepest`）が入ります。すき間は、付属品の点と面の中心から曲面までの距離で測り、めり込みは負の値です。測るのは沿わせた直後の静止した形だけで、骨で動かしたあとのすき間は測りません。

- `gap_max` は、ガイドの点ごとのすき間に加えて、付属品自身の断面（ガイド上の同じ位置に3点以上あるもの）も調べた最大値です。場所は `widest`（`along` はガイドの点番号で、小数は点の間）に入ります。ガイドの点が付属品の断面より少ないと、点の間で付属品が浮きやすいので、断面の列数に合わせてください。
- めり込みの向きは曲面の面の向きで決まります。面が裏返った曲面では、外側にある付属品も全部めり込みと数えます。`inward_hits` がガイドの点数と同じなら、曲面の向きを確かめてください（筒の内側に沿わせたときも同じ値になります）。
- `follow_skin` は、断面ごとに一番近い曲面の点のウェイトを1つ写します（点の間は補間しません）。骨を大きく曲げたときにめり込まないかは、組み立てたあとに確かめてください。
- ジョブが止まったときは、応答に理由（どのガイドの点が、なぜ曲面に届かないかなど）が入ります。

中身は、サーバーが書いた決まった VEX のサブネットです（要求からは検証済みの数値しか入りません）。ワーカーは、当たった点が面の上にあること、Python で計算し直した位置と 1e-4 m 以内で合うこと、断面の中の辺の長さが変わらないこと（`section_max_change`）を確かめます。

### 軽い閉じた形に部品を追従させる（shape_follow）

`shape_follow` ノードは、細かい部品（入力0）を、軽い閉じた形の動きに付いて行かせます。入力1が動く前、入力2が動いた後の形で、点と面が同じ順の同じ形にします（5000点まで。`sim_softbody` の入力と出力など）。部品の各点には、軽い形の全部の点から、近い点ほど重く見た最小二乗の回転と移動を1つ決めて与えます。`rigid_group` の部品は、部品ごとに1つの回転と移動だけで動くので形が変わりません。`pin_group` の点は動きません。どちらも `rigid_falloff`・`pin_falloff` で周りになじませられます。

結果の `shape_follows` に、硬い部品の中の距離の変化（`rigid`）、固定した端（`pins`）、部品どうしのすき間の始めと終わり（`joints`）、辺の伸び（`edges`）が入ります。ワーカーは、点と面が変わらないこと、滑らかな動きを一部の点について Python で計算し直した値と合うこと、硬い部品の中の距離と固定点が変わらないことを確かめます。使い方は [CLOSED_BODY.md](CLOSED_BODY.md) にあります。

### 形を彫り、細部を画像に焼き込む（sculpt・voxel_build・voxel_remesh・sculpt_detail・uv_auto・bake）

`sculpt` は、位置・半径・強さ・通り道で書いた筆（盛る・クレイ・クレイビルドアップ・ムーブ・へこませる・ならす・つまむ・膨らませる・溝・マスク）を最大40筆、順に行います。`sculpt_mirror` は片側の変形を反対側に写し、`voxel_build` と `voxel_remesh` は形をボリュームとして足し引きし、均一なメッシュに作り直します。`sculpt_detail` はしわ・毛穴・布目・ノイズ・画像の細かい起伏、`uv_auto` は切れ目探し・展開・配置をまとめて行います。結果の `sculpts` に、筆ごとの動いた点数と距離、体積、UVの島の数と、警告が入ります。

`uv_auto` の `tries` は案を8つまで作って一番良いものを使い、`uv_view` は2DのUVマップと3Dモデルを並べたページをブラウザーで開きます。使用率などの読み方は [UV_LAYOUT.md](UV_LAYOUT.md) にあります。

`bake` ブロックは、軽いメッシュ（`low`、既定は出力）に、細かい形（`high`）のノーマル・AO・高さ・曲率と、角の擦れ・くぼみの汚れから作った色・粗さ・金属感を焼き、`artifacts/bake/` にPNGで書きます。解像度は128〜1024、解像度の2乗×`samples` は1024×1024×32までです。親プロセスはPNGをもう一度読み、記録と合うことを確かめます。使い方は [SCULPTING.md](SCULPTING.md) にあります。

### 三面図・四面図から素体とテクスチャを作る（turnaround_body・paint）

`turnaround_body` は、法線マップが描かれた正面・横・背面の絵から、四角形だけの閉じた素体メッシュを作ります。辺は手足を輪切りにする向きに流れ、曲がりの強い所ほど面が細かくなります。面の数は `target_quads` でおおよそ指定します。斜め・上面の絵を足すと形がより正確になり、ほかの絵と合わない絵は外して警告します。`paint` ブロックは、色付きの三面図・四面図から、継ぎ目の見えない色テクスチャ `artifacts/paint/color.png` を作ります。絵に描かれた陰影は `remove_lighting` で取り除けます。すでにあるメッシュにも使えます。使い方は [TURNAROUND.md](TURNAROUND.md) にあります。

### 注釈とパーツ名（review_*・part_group・part_names）

人がブラウザーの画面でモデルに書いた注釈とパーツ名を、AI が読んで直しに使います。`part_group` は1つのパーツを面のグループに、`part_names` は全部のパーツを `name` 属性にします。手順、画面、JSON でのやり取りは [MODEL_REVIEW.md](MODEL_REVIEW.md) にあります。

### 変形の差分を保存し、強さを変えて使う（shape_save・shape_apply・shape_transfer・shape_compare）

`shape_save` は、変える前（入力0）と変えた後（入力1）の差を、名前を付けて点属性に保存します。`shape_apply` は、`weights` に書いた強さ（-1〜2、16個まで）で差分を足します。強さは `w_<名前>` のスライダーになり、`wedge` や `node_ops` で動かせます。`shape_transfer` は面の構成が違う形へ差分を移し、`shape_compare` は変化の量を色で見せます。点の色（`Cd`）の差も保存・適用します。

結果の `shape_keys` に、動いた距離、裏返った面・折れた辺・つぶれた面の数、面が裏返らない強さの割合（`safe_share`）と、警告が入ります。ワーカーは、適用した位置と色を Python で計算し直した値と比べ、強さがすべて 0 のときに元と完全に同じであることを確かめます。使い方は [SHAPE_KEYS.md](SHAPE_KEYS.md) にあります。

### 見た目を保って、四角形のままポリゴンを減らす（quad_reduce）

`quad_reduce` は、元の形からのずれが `max_deviation`（一番長い辺に対する%、既定0.3）に収まる最小の面数を自動で探すか、`count` のおよその面数まで減らします。四角形、UV、材質の境目、折れ目、陰影、ウェイトを保ち、三角形だけのモデルは先に四角形へ組み直します。応答の `quad_reduces` に、前後の面数、四角形の割合、両方向で測ったずれ、UVのずれと警告が入ります。使い方は [QUAD_REDUCE.md](QUAD_REDUCE.md) にあります。

### 素材を重ねて質感を作る（surface と、模様・マスク・合成の COP2 ノード）

`surface` ブロックは、28種の素材から選んだ層を1〜6枚積み、`base_color`・`normal`・`roughness`・`metallic`・`ao`・`height`・`orm` の PNG を `artifacts/cop/` に書きます。2枚目からの層には、斑点・角・くぼみ・高い所・低い所・模様・画像のマスクを付けます。`bake` の曲率・AO・ノーマルを、同じジョブからも、検証済みの前のジョブからも（ジョブ番号と sha256 で）使えます。中身は `textures` と同じ COP2 ネットワークに展開されるので、保存・再読み込み・画素の照合も同じように行います。`apply: 1` で材質を作って出力に割り当てます。

`textures` には、継ぎ目のない模様（`cop_tile_noise`・`cop_cells`・`cop_bricks`・`cop_weave`・`cop_scratches`・`cop_scatter`）、マスクと合成（`cop_gradient_map`・`cop_scan`・`cop_warp`・`cop_mask_mix`・`cop_height_mix`・`cop_normal_mix`・`cop_height_ao`・`cop_height_curvature`・`cop_wear_mask`・`cop_make_tile`）、画像の読み込み（`cop_image`）があります。計算式は固定で、値だけを受け取ります。使い方は [SURFACES.md](SURFACES.md) にあります。

### 布・ソフトボディ・粒・Solver SOP・剛体（sim_cloth・sim_softbody・sim_grains・sim_solver・sim_rigid）

`sim_cloth` ノードは、入力0の形状を Vellum の布として落とし、`frame`（2〜120、既定48）の時点の形を出します。入力1につないだ形状は動かない衝突物になります（省略可）。中身は `vellumconstraints`（cloth）→ `vellumsolver` → `timeshift` → `attribdelete` の決まった並び（下の項目を使うと、その分のノードが決まった位置に入ります）で、パラメータは `bend_stiffness`（曲げの硬さ 0.0001〜100）、`thickness`（厚み 0.001〜0.2 m）、`ground`（y=0 の地面、既定あり）、`substeps`（1〜5、既定2）、`self_collisions`（自己衝突、既定あり）です。出力には P と、元にあった N・uv・Cd だけを残し、解法の途中の属性（速度や質量など）は消します。

`pin_group` に上流の `group_box`・`group_normal`・`group_combine`・`group_every` ノードの id を書くと、そのグループの点（面のグループなら、その面の点）に `stopped`=1 を付けて動かさずに残します（布を肩などに留めるとき。17.5 の `vellumconstraints` の pin 設定では留まらなかったので、この方法にしています）。グループが1点も含まないときは止まります。固定と自己衝突を一緒に使うと、保存した HIP から計算し直したときに同じ形にならなかったので、`pin_group` には `self_collisions: 0` が要ります。`keep_attributes` に点属性の名前を8つまで（英数字と _、空白1つで区切る）書くと、N・uv・Cd に加えてそれも残します（たとえば `boneCapture` を残すと、シミュレーション後の形をそのままスキンの部品に使えます。`stopped` は残しません）。Core 17.5.460 で、円柱の腕（428点、boneCapture 付き）の付け根を点グループと面グループで留め、留めた点が 0 m 動き、ほかの点は最大 1.24 m 垂れ、boneCapture が元と同じであること、空のグループと自己衝突付きの指定を断ることを確かめました。

重ね着や細かい服のための項目です（どれも省略でき、指定しなければ中身は変わりません）。手順・値の選び方・注意点は [重ね着と細かい布の作り方](LAYERED_CLOTH.md) にまとめています。

- `pin_strength`：入力0の点にある、0〜1の数値の属性の名前。1の点は動かず、0の点は自由、その間の点は元の位置へ、強さに応じた硬さで引き戻されます（Vellum の soft pin。硬さは1の手前で1000、強さが0.25下がるごとに1/10）。属性を作るには `vex_wrangle`（承認が要ります）か、属性を持つ前のジョブの出力を使います。
- `pin_falloff`：属性の代わりに、`pin_group` のまわりのこの距離（m）で、強さを1から0へなだらかに下げます。どちらも `self_collisions: 0` が要ります。
- `proxy_points`（50〜4000、0 で使わない）：布を多くてもこの点数に減らした軽い布で解き、元の点を動かします。元の布は20000点まで、点の数 × `frame` は軽い布の点の数で数えます。離れた部分が複数あれば、点数は PolyReduce が全体で配分し、部分が1つでも消えるときは止めます。軽い布の点は元の布の点から選ばれ、出力の点属性 `cloth_src`（従う元の点の番号3つ）と `cloth_weight`（その重み。合計1）が対応を表します。`subdivide`・`smooth`・`thicken` とは一緒に使えません（後ろのノードで行います）。
- `seam_distance`（既定0.0005 m）：始めにこの距離以内にある、別々の部分の点の組を縫い目とみなし、終わりのすき間を調べます。4 cm 離したパネルのように、始めから離れている組は数えません（`stitch_group` で寄せたすき間は報告されません）。離れるのを防ぐには `stitch_group`・`stitch_target` を使うか、先に `fuse` でつなぎます。

`sim_cloth` と `sim_solver` の結果の `simulations` には、`cloth` と `seconds` が入ります。

- `pins`：固定（`fixed`）・部分固定（`partial`）・自由（`free`）の点数、強さの分布（`strength_histogram`、0から1まで0.1ずつの10区間）、固定点の最大移動量（`fixed_max_move`）、部分固定の最大と平均の移動量。
- `edges`：元の形に対する辺の長さの変化の割合（`max_stretch` 0.05 は5%の伸び、`max_shrink`、`mean_change`）と、5%を超えて変わった辺の割合（`over_5_percent`、0〜1）。最大値は1本の辺だけでも大きくなるので、割合と合わせて見ます。`proxy_points` を使うと、軽い布の折り目をまたぐ細かい辺は短く出ます。
- `motion`：最後の2フレームの点の速さの最大と平均（m/s）。最後のフレームの最大が0.05 m/s 以下なら `settled` が true です。
- `contacts`：衝突物に触れた点（`collider_points`）、地面に触れた点、衝突物の内側にある点（`points_inside`）、面を突き抜けた辺の数（`crossings`）、一番近い距離（`min_gap`、内側なら負）。衝突物がなければ、地面以外は null です。内外は衝突物の面の向きで決めるので、面を外向きにしておきます。
- `seams`：離れた部分の数、縫い目の点の組の数、すき間の最大と平均、厚みの2倍より開いた組の数（`opened`）。
- `proxy`：軽い布の点数、部分ごとの元の点数と軽い布の点数、元の点と軽い布の面の最大距離（使わなければ null）。
- `warnings`：使う前に確かめてほしいこと。`edge_stretched_over_50_percent`（辺が元より5割を超えて伸びた。形が壊れている可能性が高い）、`cuts_into_collider`（衝突物に食い込んでいる）、`seam_opened`、`still_moving` のうち、当てはまるもの。
- `seconds`：準備（`setup`）、計算（`solve`）、保存した HIP を開き直しての再計算（`reload`。ジョブ全体で1つの値）。

グループが空、属性がない、軽い布にできないなどでシミュレーションのノードが止まったときは、応答にそのノードと理由が入ります。

`sop_graph_estimate` の `simulations[].group_points` は、留める・貼る・縫うグループの点数を Houdini を起動せずに数えます。数えられるのは、`grid`・`box`・`xform`・`merge`・`triangulate`・`attribcreate`・色や UV のノードと、点を選ぶ `group_box`・`group_every`・`group_combine`・`group_rename` だけでできた流れです。ほかのノード（`remesh` やファイルの読み込みなど）があるときは `points` が null になり、`reason` に理由が入ります。0点のグループは `hints` で知らせます。

布を体に沿わせる・縫う・仕上げるための項目もあります（どれも省略でき、指定しなければ中身は上のままです）。

- `attach_group`：上流の group_* ノードの id。そのグループの点（面のグループならその面の点）を、入力1の衝突物の一番近い面の上に Vellum の attach 拘束で貼り付けます。入力1の衝突物が要ります。最大距離は付けません（17.5.460 では、最大距離が布と体のすき間より小さいと何も言わずに拘束が0本になるため）。
- `stitch_group` と `stitch_target`：上流の group_* ノードの id を2つ。`stitch_group` の各点を `stitch_target` の一番近い点に Vellum の stitch 拘束で縫い合わせます。縫い目の長さは縫う前の距離 × `stitch_rest_scale`（0〜1、既定1）で、1 ではすき間を保ったまま留め、0 で引き寄せて閉じます（布の厚みの2倍で止まります）。
- attach と stitch は、解く前に拘束が増えたかを数え、1本もできないとき（グループが空など）は止めます。
- `drape`：1 にすると Vellum Solver の代わりに Vellum Drape で解きます。中身は時間を 1/5（time scale 0.2）に遅くした静かな解き方で、布が暴れずに体へ落ち着きますが、同じフレーム数では 1/5 しか進まないので `frame` を多めにします。
- Post-Process（最後のフレームの形に Vellum Post-Process をかけます）：`subdivide`（`none` 既定・`catmull`・`loop`）と `subdivide_depth`（1〜2）で細かくし、`smooth`（0〜2、spatial blur）でならし、`thicken`（0〜4、0 で使わない）で布の厚み × `thicken` の厚みを付けます。Post-Process は法線を出さないので、その後に頂点法線（cusp 60 度）を付け直します。点の数が増えるので、見積もりは subdivide 1段につき6倍、thicken で3倍として上限（1ノード20000点）と比べます。`keep_attributes` の属性は Post-Process で補間されます。

Vellum Rest Blend は入れていません。出力では P・N・uv・Cd 以外を消すので、落ち着いた形を2つ目の `sim_cloth` の入力0につなぐと、その拘束は落ち着いた形を元の形として作られます。Core 17.5.460 で、球に掛けて48フレーム落とした布を、重力なしで拘束を作り直して24フレーム回すと最大 0.00005 m しか動きませんでした（Rest Blend を通した拘束では 0.059 m、元の拘束のままでは 0.76 m 戻ります）。

Core 17.5.460 で、閉じた円柱（体）の外側に開いた筒の布（640点）を置き、上端40点を `attach_group` で貼ると、上端は体から約 0.02 m（厚みの2倍）で止まり、布は y 0.88〜1.68 に留まりました（貼らないと地面まで落ちます。OBJ とレンダーつきで約27秒）。0.05 m 離した2枚の grid（450点）の端どうしを `stitch_rest_scale: 0` で縫うと、端のすき間は 0.020〜0.021 m に閉じました（約15秒）。25×25 の grid（625点）を `drape: 1`・`frame: 120` で球に掛け、`subdivide: catmull`・`smooth: 0.1`・`thicken: 1` で仕上げると 4994点・4992面になり、頂点法線つきで GLB でも通りました（レンダーつきで約43秒）。点のない `attach_group` や `stitch_target` は止まり、`subdivide: loop`・`subdivide_depth: 2` の 625点は見積もり 22500点で断ります。attach と stitch のジョブは、保存した HIP を開き直して計算し直した形が返した形と一致しました（最大誤差 5e-9 m）。Drape は hython で保存・開き直し・再計算して差が 0 でした。

上限は、布の点が4000まで、点の数 × `frame` が150000まで、衝突物の点が5000まで、1つのジョブに2つまでです。シミュレーションを含むジョブは240秒まで動きます。保存した HIP を開き直して中のノード・値・配線が要求どおりかを確かめ、結果の `simulations` に点の数と、そのフレームでの外接箱を入れます。

同じ形で、布の代わりに次の2つも使えます。`frame`・`ground`・`substeps` と入力1の衝突物は共通です。

- `sim_softbody`：入力0の閉じた形を、布の皮（`bend_stiffness` 既定1、`thickness`）と中身で、弾むかたまりとして落とします。中身は `interior` で選びます。
  - `pressure`（既定）：中の圧力（`pressure` 0.5〜3、1で元の体積、1より大きいと膨らむ）で支える、空気の入ったボールのような中空の体です。
  - `struts`：Vellum のストラット（各点から体の内側へ張る支柱）で中身を支える、グミのように詰まった体です。`strut_stiffness`（1〜10000、既定30）、`struts_per_point`（1点あたりの本数 1〜4、既定1）、`strut_damping`（揺れの減衰 0〜1、既定0.1）を決められ、`pressure` は使いません。ストラットは法線の向きで内側へ張るので、外向きの法線を持つ閉じた形が要ります。1本もできないときは止めます。Core 17.5.460 で、642点の球を既定値で落とすと着地で約11%潰れ、120フレームで元の高さの約96%まで戻って落ち着きました（硬さ1000ではほとんど変形せず、1〜10では潰れたまま戻りません）。
  - 一部を留める：`pin_group`・`pin_strength`・`pin_falloff`・`keep_attributes` を `sim_cloth` と同じ書き方で使えます（`pressure` でも `struts` でも）。留めるときは `self_collisions: 0`（既定は1）が要ります。グループが空なら止まります。
  - 結果の `body` に、固定点の数と移動（`pins`）、支柱の本数（`struts`）、体積比（`volume`）、面の反転と折れ（`faces`）、自己交差（`self_intersections`）、固定点を除いた速度（`motion`）、接触（`contacts`）、辺の伸び（`edges`）、`warnings` が入ります。手順と読み方は [閉じた柔らかい形の一部を固定し、部品を追従させる](CLOSED_BODY.md) にあります。
  - 上限は布と同じです。
  - 結果の `simulations` には当たり判定も入ります。`contacts` は、このノードの id と、触れた相手（`ground` か、衝突物の面の `name` の値、`name` が無ければ `collider`）の組を並べ替えたもの、`first_contact_frames` はそれぞれ最初に触れたフレーム、`contact_count` は組の数です（500組まで、超えると `contacts_truncated`）。衝突物は、体の点が一番近い面から厚みの2倍以内にあれば触れたとみなし（Ray SOP の最小距離）、地面は Vellum が当たりを報告し、かつ y が厚みの2倍以下の点があれば触れたとみなします。`end_intersections` は、最後のフレームで体が衝突物にめり込んでいる箇所の数です（Intersection Analysis SOP、三角形にした衝突物と比べます）。
- `sim_grains`：入力0の閉じた形の中を `grain_size`（0.02〜0.5 m、既定0.1）の粒で埋めて、砂のように崩します。粒は2000個まで（細かすぎると解く前に断ります）で、ポリゴンを返すために粒1つを正八面体1つ（6点）にして出します。

- `sim_solver`：Solver SOP です。前のフレームの形に、毎フレーム同じ決まった3段（`translate`・`rotate`・`scale` の移動、`smooth` のならし、`push` の法線方向の押し出し）をかけ続け、`frame` の時点の形を出します。値はどれも1フレームあたりの量で、`translate` は各軸 −1〜1、`rotate` は −30〜30 度、`scale` は 0.9〜1.1、`smooth` は 0〜5、`push` は −0.05〜0.05 です。中に置くのは点の数を変えないこの3つの SOP と、使うときだけ入る下の層の段です。点は10000まで、点の数 × `frame` は600000までです。保存した HIP では、Solver SOP の中の決まったノード群と3段の値・配線も確かめます。
  - 内側の層を避けながら伸びを戻す：入力1に下の層（体や内側の服。5000点まで、面は外向き）、入力2に休止形（入力0と点と面が同じ形。省略すると始めの形）をつなぐと、上の3段のあとに、決まった VEX が毎フレーム、辺の長さを休止形へ戻す計算を `stretch_iterations` 回（0〜50、既定0）くり返し、そのつど点を下の層から `collide_gap`（既定0.002 m）だけ外へ出します。`stretch_strength` は1回に直す割合、`collide_depth`（既定0.05 m）は、これより深く内側にある点を別の側の面とみなして動かさない距離です。`pin_group`・`pin_strength`・`pin_falloff`・`keep_attributes` も `sim_cloth` と同じ書き方で使え、部分固定の点は強さの分だけ動きが小さくなります。点の数 × `frame` × `stretch_iterations` は1500000までです。伸びと層どうしの交差は、上の `cloth` の `edges` と `contacts` に出ます。

- `sim_rigid`：パックした剛体です。入力0の形状をピース（`pieces` が `connected`（既定）ならつながった部分ごと、`name` なら面の `name` 属性の値ごと。文字列でも、17.5 の `voronoifracture` が出す整数でもよい）に分けて Pack SOP で1ピース1つのパック済みプリミティブにし、Solver SOP の中で毎フレーム、決まった VEX（サーバーが書いたもの。リクエストからは検証済みの数値とグループ名しか入りません）で各ピースの位置・向き・速度・角速度を進めます。重力（`gravity` 0〜20 m/s²、既定9.81）、y=0 の地面（`ground`）、ピースどうしと入力1の動かない衝突物（任意のポリゴン、5000点まで）との当たり判定と、跳ね返り（`bounce` 0〜1、既定0.2）・摩擦（`friction` 0〜2、既定0.6）を解きます。当たり判定の形はピースごとの向き付き外接箱（世界軸・主軸・大きい面6枚の向きから体積が一番小さいもの）で、`sphere_group` の面を含むピースは外接球です。`static_group` の面を含むピースは動かない土台になります（どちらも上流の `group_box`・`group_normal`・`group_combine`・`group_every` の id）。ほかに `density`（1〜20000 kg/m³、既定1000）、`initial_velocity`（初速、各軸 −20〜20 m/s）、`substeps`（1〜10、既定4）、`frame`（2〜120、既定48）があります。最初から重なっているピースどうし（割ったばかりの破片）は、離れるまでお互いを無視します。出力はアンパックしたポリゴンで、P と元の N・uv・Cd と、ピースの名前を文字列にした面の `name`（`connected` なら `piece0`・`piece1`…、整数の name なら `piece<番号>`）だけを残します。上限は入力の点が20000まで、ピースが200まで、ピースの数 × `frame` × `substeps` が120000までで、ピースの数は解く前に数えて断ります。結果の `simulations` には、ふつうの項目に加えて `pieces`（ピースの数）と `moving`（最後のフレームで 0.05 m/s より速いピースの数）と、何が何に当たったかが入ります。`contacts` はシミュレーション中に 0.01 m 以内に触れた組 `[a, b]`（ピース名か `ground`・`collider`、組の中も全体も並べ替え済み）、`first_contact_frames` はそれぞれが最初に触れたフレーム、`contact_count` は組の数で、500組を超えると先頭500組だけを返して `contacts_truncated` が true になります。`end_intersections` は最後のフレームで本当にめり込んでいる組（ピースどうし、ピースと地面、ピースと衝突物）の数で、`max_penetration` はいちばん深いめり込み（m）です。サーバーの決まった VEX が、各ピースの角・辺の中点・面の中心が、ほかの閉じたピースの中（凸なピースは面の平面で、それ以外は最も近い面までの距離で判定）や y=0 より下、衝突物の裏側にどれだけ入っているかを測ります。触れているだけの面や、割ったばかりの破片の接している面は深さがほぼ0なので数えず、0.005 m より深い組だけを `end_intersections` に数えます（`max_penetration` はそれより浅くても報告します。静かに積んだ箱でもおよそ 0.001 m になります）。割ったばかりの破片は最初から隣と触れているので、その組は最初のフレームから入ります。箱・球より複雑な形は外接箱で当たるので、くぼみには入り込みません。

Houdini Core 17.5 では DOP Network 自体が編集禁止なので、Bullet の剛体や Pyro の煙は作れません（Solver SOP の中の DOP は Houdini が作る既定のままなので動きます）。剛体は上のとおり、Pack SOP と Solver SOP だけで動かします。Core 17.5.460 で、球を Solver SOP で48フレーム回しながら持ち上げて約14秒（OBJ とレンダーつき）、32×32 の布を球に掛けて60フレームで約34秒（OBJ とレンダーつき）、GLB でも通ること、球のソフトボディを段に落として60フレーム約53秒（OBJ とレンダーつき）、同じ球から506粒を崩して約17秒（GLB）で通ることを確かめました。`sim_rigid` は、少しずつずらして積んだ箱5つと球3つ（球は `sphere_group`）を傾けた板（入力1）の上に落として48フレーム約5秒（OBJ、GLB でも通る）、30個に割った立方体（`voronoifracture`、`pieces: name`、初速 x 1 m/s）を48フレーム落として約9秒（OBJ）、レンダーつきでそれぞれ約18秒・約22秒で通り、どのピースも形が変わらず（点の間の距離の誤差 1e-6 m 未満）、地面へのめり込みが 2 mm 以内に収まり、積んだ箱どうし・箱と地面・球と板・球どうしの16組が当たりとして返ることを確かめました。めり込みの判定は、静かに積んだ箱2つで `end_intersections` 0（`max_penetration` 0.001 m）、箱の上に小さい箱を落としても 0（0.001 m）、0.2 m 重ねて置いた箱2つで 1（0.2 m）、解く前の200個の破片で 0（2e-7 m、約0.5秒）でした。破片を解くと、外接箱が床から押し上げた破片が無視している隣にめり込むので、30個で57組（最大 0.16 m）が返ります（ソルバーの限界で、判定の誤りではありません）。hython だけの計測では、200個の破片で48フレーム×4サブステップが約12秒、120フレーム×10サブステップが約64秒でした。

### COP2で画像を作る（textures）

`sop_graph_job` に任意の `textures` を付けると、`/img/job_textures` に COP2 のネットワークを作り、`outputs` に挙げたノードの画像を `artifacts/cop/<id>.png`（8bit RGBA、色はsRGB）に保存します。任意の `output_options` で、出力ごとに PNG の形式を変えられます。`{"<出力の id>": {`color_space`: `srgb` か `linear`, `opaque`: true か false}}` の形で、`outputs` に無い id や知らないキーは断ります。`"color_space": "linear"` にすると、RGB を sRGB の曲線に通さず、0〜1 に収めて `round(255 × 値)` で 8bit にし、sRGB チャンクを付けずに書きます（法線・ラフネス・高さなどのデータ用の画像向け）。`"opaque": true` にすると、すべての画素のアルファを 255 にします。書かない出力、書かないキーは従来どおり（sRGB、アルファは COP の A 面、A 面が無ければ 1）です。ただし `cop_height_to_normal` と `cop_channel_pack` の出力はデータ用なので、`color_space` を書かなければ `linear` になります。使えるのは次の44種で、パラメータは型・範囲つきのリテラル値とメニュー値だけです。

- 生成（入力0）：`cop_color`、`cop_colorwheel`、`cop_font`、`cop_noise`、`cop_ramp`、`cop_shape`
- フィルタ（入力1）：`cop_blur`、`cop_bright`、`cop_clamp`、`cop_colorcorrect`、`cop_contrast`、`cop_defocus`、`cop_edge`、`cop_emboss`、`cop_expand`、`cop_flip`、`cop_gamma`、`cop_grain`、`cop_height_to_normal`、`cop_hsv`、`cop_invert`、`cop_levels`、`cop_median`、`cop_mono`、`cop_quantize`、`cop_radialblur`、`cop_sharpen`、`cop_streak`、`cop_transform`
- 合成（入力2、入力0が前景A・入力1が背景B）：`cop_add`、`cop_atop`、`cop_blend`、`cop_diff`、`cop_inside`、`cop_max`、`cop_min`、`cop_multiply`、`cop_outside`、`cop_over`、`cop_screen`、`cop_subtract`、`cop_under`、`cop_xor`
- チャンネル合成（入力1〜4）：`cop_channel_pack`

`cop_height_to_normal` は、高さの画像を接空間の法線マップ（正規化済み、`0.5 + 0.5 × n`、平らな所は `[0.5, 0.5, 1]`、アルファ1）に1ノードで変えます。`height_scale`（0〜10、既定 0.05）は「値1の高さが画像の幅の何倍か」で、解像度を変えても傾きは同じです（1画素あたりの強さ s で考えるなら `s / resolution`）。`source`（`lum`・`red`・`green`・`blue`・`alpha`）は高さに使うチャンネル、`method` は `sobel`（既定）か `central`、`wrap` は端で反対側を読む `repeat`（既定、繰り返し模様向け）か端の画素を使う `clamp` です。`cop_noise` のように端がつながらない高さに `repeat` を使うと、外周1画素の傾きが急になって線が出ます。`clamp` にするか、`cop_flip` で左右（と上下）を反転した画像を `cop_blend`（`factor` 0.5）で重ね、端がつながる高さにしてから渡してください（`cop_transform` の縮小と `mirror` では、折り返しに線が出ます）。緑は +V（OpenGL・glTF 向き）で、`flip_green: 1` にすると −V（DirectX 向き）になります。`cop_emboss` は光を当てた浮き彫りの画像を作るノードで、法線マップ用ではありません。

`cop_channel_pack` は、1〜4枚の画像のチャンネルを1枚の RGBA にまとめます。`red`・`green`・`blue`・`alpha` のそれぞれに `"<入力番号>.<lum|red|green|blue|alpha>"` か `"zero"`・`"one"` を書きます。既定は ORM 用（入力0が AO、入力1がラフネス、入力2がメタリック、アルファ1）です。メタリックの画像が無ければ `"blue": "zero"` にして入力を2つにします。入力は0から順につなぎ、つないだ入力はどれかのチャンネルで使います。

この2つは標準の VOP COP2 Filter の中に、サーバーが決めた固定の VEX を入れて作ります。要求からコードは受け取らないので、VEX の承認は要りません。albedo・normal・ORM の端がつながる3枚を11ノードで作る例は [example_pbr_textures.json](example_pbr_textures.json) です。Core 17.5.460 の実ジョブで、`source`・`method`・`wrap`・`flip_green` を変えた法線と4入力の合成を、Python で計算し直した値と比べて差が 0.00025 以下（8bit の1段階より小さい）であること、平らな高さが `[128, 128, 255]` になること、1024px の法線と合成の2枚で約24秒かかることを確認しました。

`resolution` は 64・128・256・512・1024 のどれか（正方形、既定256）。ノードは24個まで、出力は4枚までで、ノード数×画素数は 24×512×512 までです（1024なら6ノード）。`cop_font` の文字は32文字までの記号つき英数字だけで、`$` や `` ` `` は使えません。COP2 の Tile は画像の大きさを変えるので入れていません。繰り返し模様は `cop_transform` の `scale` を1未満にし `wrap` を `repeat` にして作ります。

作った画像はマテリアルのテクスチャにできます。`materials` の各項目に `base_color_texture`・`roughness_texture`・`metallic_texture`・`emission_texture` として出力IDを入れると、`$HIP/cop/<id>.png` を読みます（値は各項目の数値に掛かります）。形には `uv` が必要です（`uv_project` など）。

保存したHIPを開き直し、全ノードの値と接続が要求どおりで、出力を計算し直すと画素が同じになることを確かめます。親プロセスはPNGを Houdini の外で読み直し、大きさとSHA-256、sRGB チャンクの有無と `opaque` が要求どおりかを照合します。応答の `textures.<id>` には、読み直した PNG から求めた `width`、`height`、`has_srgb_chunk`、`min_alpha`（0〜255 の整数）、`mean_rgba`（R・G・B・A それぞれの平均、0〜1）が入るので、クライアント側でPNGを開き直さずに確かめられます。平均は保存した 8bit の値のままで、sRGB の出力をリニアに戻してはいません。Core 17.5.460 で最初の35種すべて（あとから足した7種も同じ流れで）を「作る→保存→開き直し→同じ画素か」で確かめ、COPのテクスチャを貼った球をレンダーして無地のときと画像が変わること、1024px の出力4枚で約39秒かかることを確認しました。`textures` を含むジョブの時間上限は105秒です。例は [example_textures.json](example_textures.json) です。

### 手続き型ノイズのテクスチャ材質（noise_material）

`noise_material` は入力の全ポリゴンに、ジョブ内で作る材質を1つ割り当てます（Houdiniの Material SOP）。ワーカーはCOP2ノイズから128×128の灰色の細部模様PNGを `artifacts/textures/<ノードID>.png` に保存し、同じ名前の PrincipledShader 2.0 をその画像と基本色で作ります。パスやシェーダー種類は指定できません。UVは前段の `uvunwrap` などで付けてください。指定できる値はすべて範囲付きです。

- `tint`：基本色（リニアRGB、各0〜1）。既定 [0.8, 0.8, 0.8]。色はテクスチャに焼き込まれ（シェーダーの基本色は白）、FBX など色指定を無視するエンジンでも色が出ます
- `frequency`：ノイズの周波数 [U, V]（各0.5〜64）。縦横を変えると筋状の模様になります。既定 [8, 8]
- `turbulence`：ノイズの重ね数（1〜6）。既定 3
- `seed`：乱数の種（0〜9999）。既定 0
- `contrast`：模様の濃淡の幅（0〜1）。明るさは 1−contrast から1の範囲になります。既定 0.3
- `weave`：格子状の織り目の繰り返し数（0〜32、0で無効）。既定 0
- `roughness`・`metallic`：シェーダーの粗さと金属度（各0〜1）。既定 0.6 と 0

`noise_material` を含むジョブは `hip_bgeo_glb` だけを受け付けます。glTF ROP が材質と画像をGLBに埋め込み、親プロセスは各材質が要求した `noise_material` のIDで埋め込みPNGを1枚持つこと、各三角形の材質が元の面の割当と一致すること、`textures` フォルダのPNGが報告のバイト数・SHA-256と一致することを照合します。応答の glb_geometry に材質を照合した面角数（source_material_corners）が入ります。

商用Core 17.5の一時フォルダでは、日本語の「表」などの符号の一部がフォルダ区切りに変換されることがあります。さらに、同じビルドのHOMは設定先をUTF-8として解釈します。起動前に、WindowsのコードページとUTF-8で同じバイト列になり、区切りと衝突しない表記を選びます。同じ実体を指す短い表記もこの条件を満たさない場合は、ワーカー起動前に理由を返します。起動後は実効一時先と設定先の実体を照合します。

### 標準SOPからゲーム用の静的GLBを出す

`sop_graph_job` の引数に `"delivery":"hip_bgeo_glb"` を指定します。同一ジョブに編集用HIP、BGEO、静的な geometry.glb を保存します。17.5.460同梱の glTF ROP が選択した出力SOPだけを書き出し、親プロセスが保存後のGLBを開いて、読み戻し済みBGEOと三角形の位置・巻き順、面角のUV（U/V）と明示法線を照合します。四角面では対角線の選択を許容します。`noise_material` を使わない限り、GLBは材質・テクスチャとアニメーションを含まない形状データです。3成分UVのWと所属情報はBGEOで保持します。応答の glb_geometry に照合した面数と属性の面角数が入ります。

GLBの位置属性の最小値・最大値は必須です。親プロセスは各成分の範囲をバイナリから計算します。UV・法線・頂点番号も、範囲の記載がある場合は照合します。要求にない材質や材質への参照がある出力は、形状専用の納品条件から外れるためエラーになります。

ワーカーは標準OBJの読込例外を専用ファイルに保存してから標準出力に通知します。読込例外が保存された後に、ワーカーが異常終了またはタイムアウトした場合も、親は同じ要求・PID・読込前OBJに対応する記録を照合します。例外の種類と数値は、プロセスの終了値と区別してMCP応答に表示されます。例外記録と復帰通知が矛盾する場合、または通知が破損している場合はローカルの PROCESS.json または TIMEOUT.json に照合状態を残します。

### 標準OBJ読込後のUV・法線

UVまたは法線を要求した標準OBJジョブでは、親プロセスが保存OBJの面角を、標準読込後にHOMから取得した値と照合します。対応は面順・点番号の並び替えを許容し、巻き順を保持します。応答の returned_obj_layers に属性別の結果、実際の所属、記録のSHA-256が入ります。65,536面角を超えて元の独立形状照合の対象外となる場合、属性にも outside_replay_limit を返します。

Copy and Transform の `rotate` はコピー1個あたりのXYZ回転角（度）、`pivot` は入力ジオメトリ空間での回転中心です。どちらも省略時は [0,0,0] です。回転だけで並べる場合は `translate` を [0,0,0] にしてください。

点属性として記録されたUV・法線は、同じ点番号を使うすべての面角で同じ値を持ちます。読込後の記録がこの条件に反すると、MCPは `inconsistent_point_values` を返し、点番号をジョブの PROCESS.json に記録します。頂点属性ではUVの継ぎ目や面ごとの法線を保持できます。
