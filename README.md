# Houdini Core 17.5 MCP server

Windows 上の **Houdini Core 17.5.460** を、MCP クライアント（Claude、Codex など）からローカル stdio で呼び出すためのサーバーです。1要求ごとに隔離した `hython` ジョブを起動し、決まった範囲の制作操作だけを行います。起動中の Houdini GUI には接続しません。

> 開発用の試作（v0.5.0）です。Houdini・SDK・SideFX Labs・ライセンスは同梱していません。

## できること

| ツール | 内容 |
|---|---|
| `sop_graph_job` | 基本 SOP 14 種と標準 SOP カタログ（Core 192 種・Labs 25 種）で最大 64 ノードのネットワークを組み、HIP・BGEO・OBJ（任意で GLB）を保存して読み戻しを検証 |
| `cop2_soil_job` | 128×128 の COP2 土素材。PNG 6 枚とソース HIP を保存 |
| `textured_soil_job` | 固定 UV の箱または平面に土素材を割り当てた HIP を保存 |
| `list_import_files` | 読み込みフォルダのファイル（bgeo・obj・ply・stl・fbx・abc・スキン付き glb・画像・骨格や動きの json）の一覧と、各ファイルの SHA-256。Houdini は起動しません |
| `hda_library_job` | 自分の HDA フォルダを調べ、`sop_graph_job` で使える資産と変えてよいパラメータを返します |
| `list_hip_files` | 自分の HIP フォルダ（.hip と .hiplc）の一覧と、開く前の安全チェックの結果 |
| `hip_inspect_job` | HIP のコピーを調理せずに開き、ノード構成・パラメータ・カメラ・ライトを返します |
| `hip_edit_job` | HIP のコピーのパラメータを範囲内で変えて別名で保存し、任意で Mantra の PNG を出します |
| `hip_rig_job` | HIP のコピーのリグに骨の列を足し、指定した範囲の点だけウェイトを書き換えて別名で保存します。ほかの点と骨が変わっていないこと、静止時に動かないことを確かめます |
| `sop_graph_estimate` | `sop_graph_job` と同じ引数で、ノードごとの見積り点数と上限までの余裕、シミュレーションの終わりの秒数や剛体のピース数の上限、通るけれど意図と違いそうな指定のヒントを返します。Houdini は起動しません |
| `sop_graph_examples` | よくある目的（布を体に掛ける、端を留めて垂らす、体に貼る、縫い合わせる、剛体を落とす、LOD、接している所をグループにする）の、そのまま見積りを通る `sop_graph_job` の要求と手順を返します。Houdini は起動しません |
| `server_status` | サーバーの状態（起動からの時間、アイドル上限、ジョブ枠の残り、直近のジョブ、各フォルダーの有効・無効と読み取り可否、起動時のコードのハッシュとコミット、ツールごとの上限、起動後にファイルが更新されたか、使えるツールと機能のキー）。Houdini は起動しません |
| `compare_skinned` | スキン付き GLB を 2 つ（読み込みフォルダのファイルか、前の assembly_job の書き出し）比べ、静止時の位置、逆バインドを通したスキンの位置、モーフ単独、骨ごとのウェイト、関節の行列について、最大の差とその頂点の番号を返します。任意のポーズでも比べられます。Houdini は起動しません |
| `compare_rebind` | 骨の位置だけを変えて付け直した GLB を元の GLB と比べ、元の位置、変わった関節の行列、非ゼロの影響と重み、古いままの逆バインドをまとめて返します。Houdini は起動しません |
| `motion_check` | スキン付き GLB を動きの各時点の姿勢にして、接地の高さ、裏返った面・折れた辺・面積のない面、関節の回転行列式を返します。Houdini は起動しません |
| `measurement_report` | 外部で測った値を対象ファイルの SHA-256 と結び付け、期待値と比べます。PNG の組は画素の差とシルエットの重なりも数えます。Houdini は起動しません |
| `session_library` | 起動時に使用者が並べておいたフォルダーの中から、このサーバープロセスの間だけ import・hip・hda・export のフォルダーを切り替えます。AI は名前だけを選び、使用者が承認画面でパスを確かめて許可します。サーバーが終わると元に戻ります。Houdini は起動しません |
| `job_result` | 要求ハッシュ（`request_sha256`）で、このサーバーで終わったジョブの結果をもう一度受け取ります。Houdini は起動しません |
| `assembly_job` | 前のジョブの出力や読み込みフォルダの bgeo・スキン付き FBX・GLB を部品として1つの HIP にまとめます。既存の骨を保ったまま揺れ用の骨の列を足し、範囲を限ってウェイトを付けられます。既存の骨とスキンウェイト（どの骨格 JSON でも、骨格なしでも可）、形状に入っているモーフ、表示の組み合わせとルールを引き継ぎ、ゲーム用の FBX・GLB（骨・スキン・モーフ・マテリアル付き。GLB の骨の静止時の向きは骨格ファイルの回転や既存の GLB に合わせられます）を書き出して読み直しで確かめます |
| `inspect_assembly` | 前の `assembly_job` のジョブIDから、組み立てた HIP のファイル依存（外への依存が0か）と、編集できるパラメータ・骨・バリアントを返します。別のフォルダーで開き直して、元と同じに調理できるかも確かめます |
| `assembly_controls_job` | 体の比率を変える操作を宣言し、条件ごとに組み直し・キャプチャのやり直し・書き出しを 1 回の呼び出しで行います。既定の値に戻した回が最初の回と頂点・モーフまで一致することも確かめます |
| `assembly_estimate` | `assembly_job` と同じ引数で、部品ごとの記録済み点数・合計と上限、表示の組み合わせの結果を返します。スキン付き FBX・GLB は骨の木・ウェイトのある骨・最大影響数・モーフも先に読みます。Houdini は起動しません |

`sop_graph_job` には次の追加機能があります：オブジェクト配置と親子付け、マテリアル（Principled ほか、VOP の Material Builder）、Mantra の 1 枚レンダー、COP2 テクスチャ、キーフレームと CHOP のアニメーション、右クリック相当の操作（スペアパラメータ、チャンネル参照、HScript 式）、Wedge（最小限の TOP）、ファイル書き出し（bgeo・obj・ply・stl・abc・fbx）、HDA 化、骨とスキンの FBX 書き出し、AI が書いた VEX（承認制）。各機能の引数と例は [production/README.md](production/README.md) にあります。

初めて使う AI 向けに、初期化応答の `instructions` に目的ごとの手順（布のドレープ、剛体、LOD、グループ、組み立てと書き出し）を入れ、`sop_graph_job` の型定義では、すべてのノードの種類に入力の意味（入力0・入力1が何か）の説明を、数値とメニューのパラメータに省略したときの既定値を付けています。

## 使い方

1. Houdini Core 17.5.460 と Python 3.12 を用意します。
2. MCP クライアントに、作業フォルダを `production/` にして次のコマンドを登録します。

```powershell
py -3.12 -B production_adapter.py
```

3. 試験だけなら Houdini は要りません。

```powershell
cd production
py -3.12 -B -m unittest discover -v
```

### サーバー起動時の設定（環境変数、すべて任意）

AI のツール呼び出しからは変えられません。MCP クライアントの設定でサーバーを起動するときに指定します。

| 変数 | 内容 |
|---|---|
| `BOUNDED_MCP_IMPORT_DIR` | ジオメトリを読み込むフォルダ |
| `BOUNDED_MCP_EXPORT_DIR` | 書き出したファイルをコピーするフォルダ |
| `BOUNDED_MCP_HDA_DIR` | 自分の HDA（.hda・.otl）のフォルダ |
| `BOUNDED_MCP_HIP_DIR` | 自分の HIP のフォルダ（元のファイルは変更しません） |
| `BOUNDED_MCP_IMPORT_DIR_CHOICES` など | `session_library` で切り替えてよいフォルダーを `名前=絶対パス` で `\|` 区切りに並べます（`_HIP_DIR_CHOICES`・`_HDA_DIR_CHOICES`・`_EXPORT_DIR_CHOICES` も同じ）。例：`shots=D:\work\shots\|props=D:\work\props` |
| `BOUNDED_MCP_LIBRARY_AUTO_APPROVE=1` | 上の一覧にあるフォルダーへの切り替えを承認画面なしで許可 |
| `BOUNDED_MCP_LABS_HDA` | SideFX Labs 17.5（リリース 1.232）の HDA ファイルの絶対パス（labs_* SOP を使うとき） |
| `BOUNDED_MCP_VEX_AUTO_APPROVE=1` | AI が書いた VEX を承認画面なしで実行 |
| `BOUNDED_MCP_HSCRIPT_AUTO_APPROVE=1` | HScript 式（node_ops）を承認画面なしで使う |
| `BOUNDED_MCP_HDA_AUTO_APPROVE=1` | コードやファイル参照を含む自分の HDA を承認画面なしで使う |
| `BOUNDED_MCP_HIP_AUTO_APPROVE=1` | コードを含む自分の HIP を承認画面なしで開く |
| `BOUNDED_MCP_IDLE_TIMEOUT_SECONDS` | 何もしない時間がこの秒数（60〜604800）続いたらサーバーを終了。未指定なら、クライアントが接続を閉じるまで動き続けます |

自動承認は、誰もコードを読まずに実行することになります。信頼できる用途だけで使ってください。

Houdini を起動するジョブは、1つのサーバープロセスにつき6回までです（一覧・見積り・状態のツールは数えません）。残りは `server_status` で確かめられ、使い切ったら MCP クライアントからサーバーを起動し直します。入力の誤りは、Houdini を起動する前に `error.data.path`（例：`parts[0].max_points`）で場所を示して拒否し、ジョブ枠は使いません。

## 確認済みの範囲

Houdini Core 17.5.460 / 同梱 Python 2.7.15 / Python 3.12 で確認しています。

- 単体・回帰試験 405 件（Windows の Python 3.12 ですべて合格。うち 26 件は Windows 専用で、Linux では実行できません）
- 各機能は、追加のたびに実機の Core 17.5.460 でジョブを走らせ、保存したファイルを開き直して確かめています。`assembly_job` の骨・ウェイト・モーフ・表示の組み合わせ・FBX・GLB は、汎用の試験データ（Mixamo 風の骨名と cm 単位、骨のロール、既定外の捕捉領域を含む）と、手元の実際のキャラクターデータ（リポジトリには含めません）で確かめました。結果は [production/README.md](production/README.md) の各節に書いています。

## 注意

- 安全性の範囲と既知の制約は [production/SECURITY.md](production/SECURITY.md) にあります。特に、**サンドボックス内から起動すると標準 OBJ の読み戻しが失敗することがあります。**
- 成果物は `production/runs/` に残ります。作品や個人のパスを含むことがあるので、公開や共有の前に中身を確認してください。

## リポジトリの構成

- `production/`：このサーバー本体（制作ジョブ版）
- ルートの `*.py` と `docs/`：以前の GUI 接続試作（起動中の Houdini に箱を作る実験）。実 GUI での動作は未検証で、既定で無効です。説明は [docs/GUI_PROTOTYPE.md](docs/GUI_PROTOTYPE.md)

## ライセンス

MIT（[LICENSE](LICENSE)）。Houdini とその SDK には適用されません。由来は [production/LICENSE-NOTICE.md](production/LICENSE-NOTICE.md) を見てください。
