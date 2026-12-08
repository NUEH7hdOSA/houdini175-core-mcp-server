# 導入・設定

## 対応範囲

現時点の対象はWindows x64とHoudini Core 17.5.460です。Houdini側はPython 2.7.15、外部adapterとテストはPython 3.12を使っています。他の17.5ビルド、FX/Indie/Apprentice、Linux/macOS、他MCPクライアントは未確認です。

単体テストはPython標準ライブラリとWindows APIだけを使用します。pip installは不要です。Houdini、Node、Codexは隔離integration試験を選ぶ場合だけ必要で、各製品の公式導入・ライセンス条件を別途満たしてください。この配布物に製品本体・SDK・ライセンスは含みません。

## 単体テスト

リポジトリのルートで `py -3.12 -m unittest discover -v` を実行します。書き込み可能なフォルダーが必要です。`case-*` などの試験記録を新規作成し、自動削除はしません。

## 隔離integration試験の実行パス

既定ではProgramFiles以下のHoudini 17.5.460とNode、APPDATA以下の既存Codex CLIインストールを探します。独自配置は、そのPowerShellプロセスだけで次の環境変数を指定できます。

- `HOUDINI_MCP_HFS`: 公式Houdini 17.5.460のインストールディレクトリ
- `HOUDINI_MCP_NODE`: 既存の信頼できるNode実行ファイル
- `HOUDINI_MCP_CODEX_JS`: 既存Codex CLIのbin/codex.js

これらはMCPから変更できず、任意コード実行ツールではありません。未知の実行ファイルや別ビルドを指定しないでください。環境変数の永続保存や既存MCP設定の変更は不要です。

integration試験には有効なCoreライセンスが必要です。hython起動は通常のライセンス取得を行います。ライセンスサーバーやキーを変更しません。試験プロセス限定の設定と新規preferencesを使い、既存GUIへは接続しません。
