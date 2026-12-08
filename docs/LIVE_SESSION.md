# 実GUI経路：開発者向け・未検証

本番ゲートはFalseです。通常の利用手順として有効化を推奨しません。GUI callback登録・解除、modal/busy時、undo、見た目は未検証です。自動操作ツールの画面取得timeoutにより実GUI試験は開始前で止まりました。別APIやセキュリティ設定変更で迂回しないでください。

## 明示的な対象・範囲の合意

対象のHoudini Core 17.5.460ウィンドウを表示・指定したうえで実施範囲を確認します。寿命は90秒以内、最初は1箱、上限は8箱です。既存形状を保護し、専用subnetだけに追加します。保存・置換・ロード・削除はしません。

## 将来の承認済み検証の順序

1. 対象ウィンドウ、現在PID、版、既存ノードと未保存シーンを安全に確認する。同名モジュールやstop handleが既にある場合は上書き・無断reloadせず中止する。
2. レビュー済みソースの `runtime_bootstrap.py` にある `PRODUCTION_ENABLED` を、その検証だけ明示的に有効にする。GUI内だけの変更では別プロセスのlauncherは有効にならない。変更元・子プロセス・読み込み済みGUIの状態を一致させる。
3. GUIのPythonメインスレッドで、対象PIDを指定して `runtime_bootstrap.start_approved(hou, expected_pid, enable=True)` を一度だけ呼ぶ。この経路は既定では拒否される。
4. bootstrapは停止ハンドル衝突と対象を確認してから、セッションIDと秘密を生成し、新規session-runs内に現在ユーザーのDPAPIで封印する。自分のHIP/UI callback登録が済んでから、一度限りの受渡しを公開する。鍵を表示・記録・argvに渡さない。
5. 一時的なstdioクライアント設定から `runtime_launcher.py --approved-session SESSION_ID` を起動する。SESSION_IDは秘密そのものではない。launcherは封印を一度だけ消費し、子adapterの匿名stdinへ渡す。恒久登録は行わない。
6. status後に新規subnetへ1箱を試す。不確かな生成は再送しない。実行成功と画面での確認を分けて記録する。

## 停止

正常停止は `gui_stop`。手動停止は同じセッションのPython Shellで `hou.session.mcp_preview_stop()`。秘密を失効させ、自分のUI/HIP callbackだけを解除します。生成物とHoudiniは残します。他人が停止ハンドルを置き換えた場合、その値を削除しません。

登録が付加前に失敗してremoveが例外になる場合、自分のcallbackが一覧にないことを確認して解除済みとします。存在または読取が未確定ならcleanup未確定としてstop handleを残し、自動で解除を再試行しません。

子起動・pipe・子終了・接続終了の失敗は署名付きabortでproducerに通知します。I/O側で失効後、次のowner tickでcallbackを解除します。通知不可またはhandoff消費不明なら別経路・再読・再接続を行わず、手動stopか期限を使います。native HOM中は安全な強制中断・自動巻戻しをしません。

停止後、GUI内の読み込み済みゲートもFalseにし、ソースもFalseへ戻します。ソースだけ戻してもGUIメモリのTrueは変わりません。callback内でファイル書換えやjoinは行いません。GUIや作品は終了・削除しません。
