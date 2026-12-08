# Houdini 17.5 bounded MCP — experimental / pre-alpha

Windows向けの、操作範囲を限定したMCP試作です。**実際のHoudini GUIへの接続は未検証です。通常利用できる完成版ではありません。**


A Windows-only developer prototype. Isolated Houdini/Core + Codex integration has been tested with fake GUI callbacks. Live GUI integration is NOT verified and is disabled by default. No Houdini SDK or runtime is bundled.

## できる範囲

| 項目 | 状態 |
|---|---|
| 標準ライブラリだけの単体・異常系テスト | Windows / Python 3.12で実施 |
| 隔離hythonで箱生成、既存ノード保護、停止 | Houdini Core 17.5.460 / Python 2.7.15で確認 |
| 実Codex stdio接続と固定ツール呼出し | Codex CLI 0.160.0 app-server経由で確認 |
| 実GUIのcallback登録・画面表示・undo | 未検証、既定で無効 |
| 任意Python・任意ノード型・任意パス・シーン保存 | 提供しない |
| テクスチャ作成、一般的なモデリング、常設登録 | この試作の対象外 |

実GUI試験は、操作ツールの画像取得がtimeoutになり開始前で停止しました。Houdini接続そのものの失敗とは断定できません。過去の一部の断続的な試験失敗も原因未解明です。

## 最初に試す

Windows上でPython 3.12を用意し、このフォルダー内で実行します。単体テストにHoudini・Node・Codexやpip依存は不要です。

```powershell
py -3.12 -m unittest discover -v
```

テストは公開ダミー値と専用の新規フォルダーを使います。既存GUI、作品、ライセンス設定を変更しません。DPAPIの試験には現在のWindowsユーザー環境を使います。

実Houdini/Codexの隔離試験は[導入手順](GETTING_STARTED.md)と[再現手順](TESTING.md)を読んでから、明示的に実行してください。新規ソフトのインストールやログインを自動では行いません。

## 仕組みと制限

外部Python 3のstdio adapterと、Houdini側のPython 2.7互換コードを分離しています。固定操作は `gui_status`、`gui_create_preview_box`、`gui_stop` の3つです。寸法は0.1〜10、1セッション最大8箱、寿命は最大90秒です。

ファイル通信と待機はI/O threadで処理し、owner threadには1件だけメモリで渡します。TCP待受はありません。署名付き要求、期限、再送・競合拒否、現在ユーザーのDPAPI封印、一度限りの受渡しを使います。これは同じOSユーザーの悪意あるプロセスを隔離する仕組みではありません。

本番ゲート `PRODUCTION_ENABLED=False` を維持してください。テスト用launcherを実GUIに接続しないでください。[実GUIの開発者向け手順と停止](LIVE_SESSION.md)は未検証経路の説明であり、動作保証ではありません。

- [導入・設定](GETTING_STARTED.md)
- [試験・再現](TESTING.md)
- [停止・失効・実GUIの境界](LIVE_SESSION.md)
- [安全性と未解決事項](../SECURITY.md)
- [検証範囲](VALIDATION.md)
- [出所・ライセンス範囲](PROVENANCE.md)

MITライセンスです。詳細は[LICENSE](../LICENSE)を参照してください。公開物に実行記録、資格情報、暗号化handoff、作品、SDKや個人用設定は含めません。

## Additional status

[Deadline/stop reliability changes](RELIABILITY.md) and [COPstance investigation](COPSTANCE.md). COPstance execution and integration are not available in this prototype.
