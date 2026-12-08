# 再現手順

## 標準ライブラリのみ

Windows / Python 3.12で、通常のユーザー権限と書き込み可能なcheckoutを使用します。

```powershell
py -3.12 -m unittest discover -v
```

外部site-packageを読み込まない確認は `py -3.12 -S -m unittest discover -v` です。テストで使う鍵・乱数注入は公開固定ダミーです。本番ゲートはFalseのままです。HoudiniやCodexがないPCでも単体テストが実行できる設計です。Windows以外ではDPAPI試験は対応しません。

## 明示的なintegration試験

既存Houdini Core 17.5.460とCodex CLIの準備後に、必要な試験だけ選びます。

```powershell
py -3.12 verify_runtime_bootstrap.py
py -3.12 verify_transport.py
py -3.12 verify_bootstrap_stress.py
```

最初の2つは実Codex app-serverのinitialize/tools-list/tools-callと、新しい隔離hythonでのHOMを検証します。callbackはfakeで、実GUI試験ではありません。モデルturnやログインは要求しません。Codex側のapp-server APIは0.160.0で確認した形に依存し、将来版の互換性は保証しません。

3つ目はfake backend/GUIと実ファイルI/Oの新しい3試行です。最大8箱、9箱目の拒否、停止、callback除去を検証します。過去の失敗の再送や復旧ではありません。

各試験はcase/test/codex-testフォルダーとローカル結果を作成します。これらは公開しません。既存設定がない場合も作成せず、存在/ハッシュの変化だけを比較します。失敗時の結果不明を成功と扱わず、同じcreateを自動再送しません。
