# Houdini Core 17.5 MCP server

Windows 上の **Houdini Core 17.5.460** を、MCP クライアント（Claude、Codex など）からローカル stdio で呼び出すためのサーバーです。1要求ごとに隔離した `hython` ジョブを起動し、決まった範囲の制作操作だけを行います。起動中の Houdini GUI には接続しません。

> 開発用の試作（v0.5.0）です。Houdini・SDK・SideFX Labs・ライセンスは同梱していません。

## できること

| ツール | 内容 |
|---|---|
| `sop_graph_job` | 基本 SOP 14 種と標準 SOP カタログ（Core 184 種・Labs 25 種）で最大 64 ノードのネットワークを組み、HIP・BGEO・OBJ（任意で GLB）を保存して読み戻しを検証 |
| `cop2_soil_job` | 128×128 の COP2 土素材。PNG 6 枚とソース HIP を保存 |
| `textured_soil_job` | 固定 UV の箱または平面に土素材を割り当てた HIP を保存 |
| `list_import_files` | 読み込みフォルダのジオメトリ（bgeo・obj・ply・stl・fbx・abc）の一覧。Houdini は起動しません |
| `hda_library_job` | 自分の HDA フォルダを調べ、`sop_graph_job` で使える資産と変えてよいパラメータを返します |
| `list_hip_files` | 自分の HIP フォルダ（.hip と .hiplc）の一覧と、開く前の安全チェックの結果 |
| `hip_inspect_job` | HIP のコピーを調理せずに開き、ノード構成・パラメータ・カメラ・ライトを返します |
| `hip_edit_job` | HIP のコピーのパラメータを範囲内で変えて別名で保存し、任意で Mantra の PNG を出します |
| `sop_graph_estimate` | `sop_graph_job` と同じ引数で、ノードごとの見積り点数と上限までの余裕を返します。Houdini は起動しません |
| `server_status` | サーバーの状態（起動からの時間、アイドル上限、ジョブ枠の残り、直近のジョブ、各フォルダーの有効・無効と読み取り可否）。Houdini は起動しません |
| `job_result` | 要求ハッシュ（`request_sha256`）で、このサーバーで終わったジョブの結果をもう一度受け取ります。Houdini は起動しません |

`sop_graph_job` には次の追加機能があります：オブジェクト配置と親子付け、マテリアル（Principled ほか、VOP の Material Builder）、Mantra の 1 枚レンダー、COP2 テクスチャ、キーフレームと CHOP のアニメーション、右クリック相当の操作（スペアパラメータ、チャンネル参照、HScript 式）、Wedge（最小限の TOP）、ファイル書き出し（bgeo・obj・ply・stl・abc・fbx）、HDA 化、骨とスキンの FBX 書き出し、AI が書いた VEX（承認制）。各機能の引数と例は [production/README.md](production/README.md) にあります。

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
| `BOUNDED_MCP_LABS_HDA` | SideFX Labs 17.5（リリース 1.232）の HDA ファイルの絶対パス（labs_* SOP を使うとき） |
| `BOUNDED_MCP_VEX_AUTO_APPROVE=1` | AI が書いた VEX を承認画面なしで実行 |
| `BOUNDED_MCP_HSCRIPT_AUTO_APPROVE=1` | HScript 式（node_ops）を承認画面なしで使う |
| `BOUNDED_MCP_HDA_AUTO_APPROVE=1` | コードやファイル参照を含む自分の HDA を承認画面なしで使う |
| `BOUNDED_MCP_HIP_AUTO_APPROVE=1` | コードを含む自分の HIP を承認画面なしで開く |

自動承認は、誰もコードを読まずに実行することになります。信頼できる用途だけで使ってください。

## 確認済みの範囲

Houdini Core 17.5.460 / 同梱 Python 2.7.15 / Python 3.12 で確認しています。

- 単体・回帰試験 319 件（うち 5 件は標準 OBJ 失敗時の記録に関する古い試験で、失敗が残っています）
- 各機能は、追加のたびに実機の Core 17.5.460 でジョブを走らせ、保存したファイルを開き直して確かめています。結果は [production/README.md](production/README.md) の各節に書いています。

## 注意

- 安全性の範囲と既知の制約は [production/SECURITY.md](production/SECURITY.md) にあります。特に、**サンドボックス内から起動すると標準 OBJ の読み戻しが失敗することがあります。**
- 成果物は `production/runs/` に残ります。作品や個人のパスを含むことがあるので、公開や共有の前に中身を確認してください。

## リポジトリの構成

- `production/`：このサーバー本体（制作ジョブ版）
- ルートの `*.py` と `docs/`：以前の GUI 接続試作（起動中の Houdini に箱を作る実験）。実 GUI での動作は未検証で、既定で無効です。説明は [docs/GUI_PROTOTYPE.md](docs/GUI_PROTOTYPE.md)

## ライセンス

MIT（[LICENSE](LICENSE)）。Houdini とその SDK には適用されません。由来は [production/LICENSE-NOTICE.md](production/LICENSE-NOTICE.md) を見てください。
