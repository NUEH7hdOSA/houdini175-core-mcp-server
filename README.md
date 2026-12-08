# Houdini Core 17.5 MCP server

Windows 上の **Houdini Core 17.5.460** を、MCP クライアント（Claude、Codex など）からローカル stdio で呼び出すためのサーバーです。1要求ごとに隔離した `hython` ジョブを起動し、決まった範囲の制作操作だけを行います。起動中の Houdini GUI には接続しません。

> 開発用の試作（v0.5.0）です。Houdini・SDK・ライセンスは同梱していません。

## できること

| ツール | 内容 |
|---|---|
| `sop_graph_job` | 許可した9種のSOP（最大16ノード・24接続）でジオメトリを作り、HIP・BGEO・OBJ（任意でGLB）を保存して読み戻しを検証 |
| `cop2_soil_job` | 128×128 の COP2 土素材。PNG 6枚とソースHIPを保存 |
| `textured_soil_job` | 固定UVの箱または平面に土素材を割り当てたHIPを保存 |

確認済みの範囲（Houdini Core 17.5.460 / 同梱 Python 2.7.15 / Python 3.12）：
- 単体・回帰試験 118件
- 標準OBJの直接読み戻しは、箱・地面と小物・人型の3入力で成功（2026-12-08）
- HIP・BGEO・GLB の読み戻し検証と、COP2 土素材の出力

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

ツールの引数と例は [production/README.md](production/README.md) を見てください。

## 注意

- 安全性の範囲と既知の制約は [production/SECURITY.md](production/SECURITY.md) にあります。特に、**サンドボックス内から起動すると標準OBJの読み戻しが失敗することがあります。**
- 成果物は `production/runs/` に残ります。公開や共有の前に中身を確認してください。

## リポジトリの構成

- `production/`：このサーバー本体（制作ジョブ版）
- ルートの `*.py` と `docs/`：以前の GUI 接続試作（起動中の Houdini に箱を作る実験）。実 GUI での動作は未検証で、既定で無効です。説明は [docs/GUI_PROTOTYPE.md](docs/GUI_PROTOTYPE.md)

## ライセンス

MIT（[LICENSE](LICENSE)）。Houdini とその SDK には適用されません。由来は [production/LICENSE-NOTICE.md](production/LICENSE-NOTICE.md) を見てください。
