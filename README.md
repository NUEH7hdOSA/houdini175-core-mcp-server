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
| `usage_guide` | 目的別（形・布・剛体・輪を沿わせる・LOD・テクスチャ・レンダー・組み立て・体の比率・ファイルの検査・HIP・HDA など）の手順と、`sop_graph_job`・`assembly_job` の説明の全文、`assembly_job` の要求のひな形を返します。クライアントが長い説明を途中で切っても、ここから全文を読めます。Houdini は起動しません |
| `tool_help` | ツールの正確な項目を、必要な分だけ返します。`{"tool"}` で項目とノードの種類の一覧、`{"tool", "nodes": ["box"]}` でそのノードのパラメータ・範囲・既定値、`{"tool", "block": "render"}` で1つの項目の中身、`{"tool", "find": "cloth"}` で言葉からノードを探せます。Houdini は起動しません |
| `sop_graph_examples` | よくある目的（布を体に掛ける、端を留めて垂らす、体に貼る、縫い合わせる、剛体を落とす、LOD、接している所をグループにする、首で頭と体に分けて別々のUVを付ける、体から服を作る、輪を手足に沿わせる、つなぎ目のない albedo・normal・ORM を作る）の、そのまま見積りを通る `sop_graph_job` の要求と手順を返します。Houdini は起動しません |
| `server_status` | サーバーの状態（起動からの時間、アイドル上限、ジョブ枠の残り、直近のジョブ、各フォルダーの有効・無効と読み取り可否、起動時のコードのハッシュとコミット、ツールごとの上限、起動後にファイルが更新されたか、使えるツールと機能のキー）。Houdini は起動しません |
| `compare_skinned` | スキン付き GLB を 2 つ（読み込みフォルダのファイルか、前の assembly_job の書き出し）比べ、静止時の位置、逆バインドを通したスキンの位置、モーフ単独、骨ごとのウェイト、関節の行列について、最大の差とその頂点の番号を返します。任意のポーズでも比べられます。Houdini は起動しません |
| `compare_rebind` | 骨の位置だけを変えて付け直した GLB を元の GLB と比べ、元の位置、変わった関節の行列、非ゼロの影響と重み、古いままの逆バインドをまとめて返します。Houdini は起動しません |
| `motion_check` | スキン付き GLB を動きの各時点の姿勢にして、接地の高さ、裏返った面・折れた辺・面積のない面、関節の回転行列式を返します。Houdini は起動しません |
| `clothes_check` | スキン付き GLB を歩く・跳ぶ・しゃがむなどの姿勢にして、服や装飾が体を突き抜ける場所を返します。任意で、ウェイトの調整と服の下の体の面の削除で直した GLB を書き、再検査します。開口部の指定、面の交差と最小距離の計測、前の版から変えた所だけの再検査もできます。Houdini は起動しません |
| `weights_check` | スキン付き GLB を動かし、伸びすぎる辺を場所ごとにまとめて返します。両端の頂点番号とウェイト、引っ張っている骨、離れた場所に紛れ込んだ骨が分かります。任意で、その場所だけウェイトを直した GLB と、伸びや骨ごとの重みで色を付けた GLB を書きます。Houdini は起動しません。[使い方](production/WEIGHTS.md) |
| `clothes_fit` | 体にめり込む服を、体の外へ少し押し出した形に直します。静止姿勢に加え、歩くなどの動きの各時点でも調べ、必要な分だけ動かします。厚みのある布は両面を、硬い飾りは全体をまとめて動かします。ほかのメッシュとウェイトは変えません。Houdini は起動しません |
| `cloth_motion_job` | スカート・コートのすそ・マントを、動く体を当たり判定にして Vellum で解きます。布の動きについていく骨とウェイトを付け、歩く・しゃがむなどの動きをアニメーションとして入れた GLB を返します。突き抜けの数を前後で比べ、良くなったときだけ書き出します |
| `cord_motion` | 飾りひも・リボン・房・三つ編み・ポニーテールを、キャラクターの動きに合わせて揺らします。ひもに骨を付け（付いている骨も使えます）、体に当たる・滑る・ひもどうしで押し合う動きを計算し、アニメーション入りの GLB を返します。Houdini は起動しません。[使い方](production/CORDS_IN_MOTION.md) |
| `picture_compare` | 参考画像（正面・横・背面・30度ずつの角度・上下など、最大12方向）をモデルに重ね、輪郭と色が違う場所を、モデル上の座標と差の厚みで返します。耳などの部位がどれだけ見えているか、目尻や鼻先がどれだけずれているかも測れます。画像・モデル・差を並べた絵は、頼んだ方向だけ付きます。150万三角形まで。Houdini は起動しません。[使い方](production/CHARACTER_FROM_PICTURES.md) |
| `picture_fit` | 出来たモデルを参考画像に合わせて自動で直します。描く→比べる→少し動かす→もう一度比べる、を中で繰り返し、いちばん合った形だけを新しいファイルにして、合わせきれなかった場所と一緒に返します。目尻や鼻先などの目印も使えます。UV・材質・骨・ウェイトは変わりません。Houdini は起動しません |
| `picture_generate` | 1枚の絵から、同じ被写体を別の向きから見た絵（向きは部位のプリセット、名前、四元数で選択。3Dがあれば12方向まで）、法線マップ、髪・顔・服などに分けた絵、閉じた3Dモデルのどれかを作ります。3Dモデルを渡すと、その形にぴったり合う絵になり、`paint` でそのまま色を付けられます。画像と3Dのモデルは、使用者が最初に1回だけ入れて、このPCのGPUで動かします（[使い方](production/PICTURE_TO_3D.md)）。Houdini は起動しません |
| `picture_trace` | 参考画像の上の線（毛束、縫い目、ベルト、服のふちなど）を、モデルの表面や空間の線に変えます。ブラシの道筋・カーブ・揺れ用の骨にそのまま使えます。Houdini は起動しません |
| `expression_morphs` | 目・口・まゆの位置を数か所指定すると、まばたき、あいうえおの口、喜怒哀楽など13種類の表情を、モーフとして GLB に加えます。描いただけの目も閉じ、閉じた口は切り開いて口の中を作れます。Houdini は起動しません。[使い方](production/EXPRESSIONS.md) |
| `parts_check` | 多数の部品ファイル（最大64）を、ジョブの前にまとめて調べます。ファイルの有無、点数、大きさ、閉じているか、裏返し、同じファイルの重複、単位の違いを一度に返し、上限に収まる `sop_graph_job` への分け方を出します。大きすぎるファイルはグループごとに分けます。Houdini は起動しません |
| `section_loft` | 位置と大きさ（または描いた輪郭）を持つ断面を並べると、すべての断面を通る滑らかな四角ポリゴンの面を作ります。胴・そで・角・取っ手・花びら・羽・マントなどに使えます。端の閉じ方、厚み、左右の複製、UV、向きの検査まで行い、GLB と OBJ を書きます。Houdini は起動しません。[使い方](production/SECTIONS.md) |
| `hair_locks` | 毛束の道筋（`picture_trace` の結果など）から、先の細い閉じた髪の束を作ります。数本を描けば間を自動で埋め、頭にめり込んだ束は外へ押し出します。正面・横・背面の絵を渡すと、髪の輪郭が絵に合うように束を動かし（`fit`）、揺れ用の骨の位置も返します。Houdini は起動しません |
| `character_rig` | 素体の形から関節の位置を見つけ、骨とスキンウェイトを付け、体・髪・服・装飾を1つのスキン付き GLB にまとめます。骨の名前は Mixamo・Unreal・VRM 式も選べます。Houdini は起動しません |
| `character_swap` | 完成したスキン付き GLB の頭・髪・服などのメッシュだけを差し替えます。骨、アニメーション、ほかのメッシュはそのまま残り、書いた後に元のファイルと比べて確かめます。Houdini は起動しません |
| `mesh_deform` | Houdini のジョブに入らない大きな GLB・OBJ（150万点まで）の、選んだ範囲だけを変形します。頂点順・面・UV・骨・ウェイト・モーフは変わらず、書いたファイルを元と照合します。範囲を小さな OBJ に取り出して Houdini で変形し、元の頂点番号に戻すこともできます。この道具自体は Houdini を起動しません |
| `mesh_untangle` | 太もも・わき・布の折り返しなど、メッシュが自分自身を突き抜ける場所を見つけ、その周りだけを両側へ押し分けた GLB・OBJ を書きます。UV・材質・骨・ウェイト・アニメーションは変わりません。Houdini は起動しません |
| `variation_check` | 1つのモデルの複数の体型や表情を、基準と比べて1つの報告にまとめます。基準との完全一致、動いてはいけない面、付属部品と取り付け面のずれ、面どうしの交差（新規・継続・解消、深さ、元の面番号。接合部の重なりと表面の貫通を区別）、揺れ骨の当たり形状を調べます。片目のまばたきと表情を重ねたときの閉じ残り、まぶたの奥行き、瞳の変形も調べます。Houdini は起動しません。[使い方](production/VARIATIONS.md) |
| `array_changes` | 2つの版の GLB・OBJ を配列ごとに比べ、変わった行だけを返します。32組までまとめて調べ、変わった部位だけの一覧にもできます。変わってよい配列を指定すると、それ以外（ウェイト・モーフ・骨・材質など）が同じかも確かめます。Houdini は起動しません |
| `skeleton_check` | 服や装飾が持つ骨と本体の骨を比べ、名前・親・初期位置・逆バインド行列の不一致と、影響するメッシュ、ずれる距離をまとめて返します。Houdini は起動しません |
| `motion_contacts` | 動いているキャラクターの部品どうしが突き抜ける場所を調べ、組ごとに一番ひどい瞬間の深さ・時刻・面番号を短く返します。Houdini は起動しません |
| `skin_update` | スキン付き GLB のウェイトと骨の初期位置だけを変えます。書いたファイルを元と配列ごとに比べ、ほかが変わっていれば残しません。Houdini は起動しません |
| `projection_check` | 形を面に投影した前後で、同じ面の傾き・隙間・面積を比べ、投影元から違っていたのか、投影で生じたのかを分けて返します。Houdini は起動しません |
| `measurement_report` | 外部で測った値を対象ファイルの SHA-256 と結び付け、期待値と比べます。PNG の組は画素の差とシルエットの重なりも数えます。Houdini は起動しません |
| `review_open`・`review_read`・`review_edit`・`review_carry`・`review_export`・`review_import` | 3Dモデルの決まった場所に、注釈（指示・指摘）とパーツ名を付けます。使用者はブラウザーの画面でモデルをクリックして書き、AI はツールで読んで直し、状態と返信を付けます。形を変えた後も同じ場所に付いていき、JSON でほかの AI とやり取りできます。パーツは `part_group`・`part_names` で Houdini のグループと名前になります。Houdini は起動しません。[使い方](production/MODEL_REVIEW.md) |
| `motion_view` | キャラクターの動きを再生するページをブラウザーで開きます。服と体が突き抜けた場所に深さの色が付き、一番ひどい瞬間へ1回のクリックで移れます。人が「直す」「問題なし」と注釈を付けてAIに返せます。ページは1つのHTMLファイルで、ほかのPCでも開けます。Houdini は起動しません |
| `motion_sound` | 鈴・木札・金具などが、キャラクターの動きに合わせて鳴る音を計算し、WAVを書き出します。素材・大きさ・響き・うなりなどを、使用者がページのつまみで聞きながら変えられます。[使い方](production/MOTION_SOUND.md)。Houdini は起動しません |
| `model_look` | 完成したモデル（GLB・OBJ）を、色だけの絵と灰色の粘土風の絵で、同じ形・同じ向きから描きます。粘土でもおかしければ形、色の絵だけおかしければテクスチャやUVの問題と分かります。`page` を付けると、左右に並べて一緒に回せるページも作ります。[使い方](production/MODEL_LOOK.md)。Houdini は起動しません |
| `uv_view` | UVの2Dマップと3Dモデルを並べたページをブラウザーで開きます。島や面をクリックすると両方で光り、テクスチャ使用率・重なり・伸びと、`uv_auto` の別案を見比べられます。Houdini は起動しません |
| `session_library` | 起動時に使用者が並べておいたフォルダーの中から、このサーバープロセスの間だけ import・hip・hda・export のフォルダーを切り替えます。AI は名前だけを選び、使用者が承認画面でパスを確かめて許可します。サーバーが終わると元に戻ります。Houdini は起動しません |
| `run_batch` | 複数の呼び出しを1回にまとめ、短い応答だけを返します。`"$1"` で1つ目の手順のIDを使えるので、見積もり→実行→画像比較を続けて頼めます。1つの元に複数の変更（`patches`）を順に試すこともできます。`best` を付けると、候補をサーバーの中で比べて一番良いものだけを返します。検査・承認・ジョブ枠は1つずつ呼ぶときと同じです |
| `job_result` | 前の応答をIDで読み直します。`{"id": "r12"}` で短い応答、`{"id": "r12", "path": "files"}` で全文の一部、`{}` で新しい順のID一覧。要求ハッシュ（`request_sha256`）でも引けます。Houdini は起動しません |
| `assembly_job` | 前のジョブの出力や読み込みフォルダの bgeo・スキン付き FBX・GLB を部品として1つの HIP にまとめます。既存の骨を保ったまま揺れ用の骨の列を足し、範囲を限ってウェイトを付けられます。既存の骨とスキンウェイト（どの骨格 JSON でも、骨格なしでも可）、形状に入っているモーフ、表示の組み合わせとルールを引き継ぎ、ゲーム用の FBX・GLB（骨・スキン・モーフ・マテリアル付き。GLB の骨の静止時の向きは骨格ファイルの回転や既存の GLB に合わせられます）を書き出して読み直しで確かめます |
| `inspect_assembly` | 前の `assembly_job` のジョブIDから、組み立てた HIP のファイル依存（外への依存が0か）と、編集できるパラメータ・骨・バリアントを返します。別のフォルダーで開き直して、元と同じに調理できるかも確かめます |
| `assembly_controls_job` | 体の比率を変える操作を宣言し、条件ごとに組み直し・キャプチャのやり直し・書き出しを 1 回の呼び出しで行います。既定の値に戻した回が最初の回と頂点・モーフまで一致することも確かめます |
| `assembly_estimate` | `assembly_job` と同じ引数で、部品ごとの記録済み点数・合計と上限、表示の組み合わせの結果を返します。スキン付き FBX・GLB は骨の木・ウェイトのある骨・最大影響数・モーフも先に読みます。Houdini は起動しません |

`sop_graph_job` には次の追加機能があります：輪やベルトを体に沿わせる `surface_fit`、軽い閉じた形の動きに部品を追従させる `shape_follow`、ブラシ・マスク・左右対称・ボクセルでの造形（`sculpt`・`voxel_build` など）、自動UVとノーマル・AO・擦れや汚れの焼き込み（`uv_auto`・`bake`）、法線付きの三面図からの四角形の素体作りと、色付きの三面図・四面図からのテクスチャ作り（`turnaround_body`・`paint`）、変形の差分の保存・強さを変えた適用・色分け表示（`shape_save`・`shape_apply`・`shape_compare` など）、素材の層を重ねて擦れ・さび・汚れのある PBR 画像一式を作る `surface`、最終的な大きさで面が残るかの検査（`final_check`）、オブジェクト配置と親子付け、マテリアル（Principled ほか、VOP の Material Builder）、Mantra の 1 枚レンダー、COP2 テクスチャ（模様、マスク、合成、法線マップ、ORM マップなど 61 種のノード）、キーフレームと CHOP のアニメーション、右クリック相当の操作（スペアパラメータ、チャンネル参照、HScript 式）、Wedge（最小限の TOP）、ファイル書き出し（bgeo・obj・ply・stl・abc・fbx）、HDA 化、骨とスキンの FBX 書き出し、AI が書いた VEX（承認制）。各機能の引数と例は [production/README.md](production/README.md) にあります。

`assembly_job` の書き出しでは、動かす部品ごとの原点と親（`hierarchy`）、揺れる付属品を独自の骨格の GLB に分けること（`accessories`）、面の上の取り付け点（`attachments`）、当たり判定（`colliders`）もできます。

初めて使う AI 向けに、初期化応答の `instructions` に、最初に呼ぶツールと目的別のツールの選び方を短くまとめています。詳しい手順は `usage_guide` で目的ごとに読めます。

AI のトークンを節約するため、ツール一覧（`tools/list`）には短い説明と項目の名前だけを載せています（約74万文字から約3万文字になりました）。ノードごとの入力の意味、範囲、既定値は、使うものだけを `tool_help` で取り出します。一度送った要求と結果には `r12` のような短いIDが付き、サーバーを再起動しても使えます。

- 見積もりをそのまま実行：`{"base": "r12"}`
- 一部だけ変えて実行：`{"base": "r12", "patch": {"wing.size*": 1.05}}`（変えた要求の応答には、元と違う項目だけが載ります）
- 前のジョブのファイルを使う：`job` と `sha256` の代わりに `{"job": "r12"}`
- よく使う要求に名前を付ける：`"save_as": "small_wing"`。次からは `{"base": "small_wing", "patch": {...}}`
- 複数の呼び出しをまとめる：`run_batch`
- 拒否された要求にもIDが付くので、直す項目だけを送り直せます。間違いは最大6か所まで一度に、使える値や近い名前と一緒に返ります
- 応答は成否・ID・警告・主要な数値だけです。詳しい内容は `job_result` で必要な部分だけ読むか、`"response": "full"` を付けます

書き方の全体は [production/README.md](production/README.md) の「前の要求を直して使う」にあります。

ツール一覧を以前のように全文にしたいときは、環境変数 `BOUNDED_MCP_TOOL_TEXT=full` を付けて起動します。どちらでも、要求の検査は同じです。

重ね着や細かい布の作り方（手順、そのまま使える要求、値の選び方、注意点）は [production/LAYERED_CLOTH.md](production/LAYERED_CLOTH.md) にあります。閉じた柔らかい形の一部を留めて吊り、部品を追従させる方法は [production/CLOSED_BODY.md](production/CLOSED_BODY.md) に、形の彫り方と画像への焼き込みは [production/SCULPTING.md](production/SCULPTING.md) に、変形の差分の保存・再適用とシェイプキーは [production/SHAPE_KEYS.md](production/SHAPE_KEYS.md) に、素材を重ねた質感の作り方は [production/SURFACES.md](production/SURFACES.md) に、動いても服が体を突き抜けないようにする方法は [production/CLOTHES_IN_MOTION.md](production/CLOTHES_IN_MOTION.md) にあります。参考画像に合わせてモデルを直し、骨を付ける方法は [production/CHARACTER_FROM_PICTURES.md](production/CHARACTER_FROM_PICTURES.md) にあります。

## 使い方

1. Houdini Core 17.5.460 と Python 3.12 を用意します。
2. このリポジトリを、自分が所有する普通のフォルダー（ドライブ直下・ネットワーク共有・ジャンクションは不可）に置きます。
3. MCP クライアントにサーバーを登録します（下の例の `C:\path\to` を置いた場所に変えます）。
4. クライアントを起動し直すか、新しいチャットを開き、AI に「`server_status` を呼んで」と頼みます。`tools` に使えるツール、`libraries` に各フォルダーの状態が出れば準備完了です。

サーバーは MCP クライアントから起動してください。クライアントのシェル（サンドボックス内）から直接起動すると、標準 OBJ の読み戻しが失敗することがあります。

**Claude Code**（プロジェクト直下の `.mcp.json`。`timeout` はミリ秒）

```json
{
  "mcpServers": {
    "houdini175": {
      "command": "py",
      "args": ["-3.12", "-B", "C:\\path\\to\\houdini175-core-mcp-server\\production\\production_adapter.py"],
      "env": {
        "BOUNDED_MCP_IMPORT_DIR": "C:\\path\\to\\io\\import",
        "BOUNDED_MCP_EXPORT_DIR": "C:\\path\\to\\io\\export"
      },
      "timeout": 1800000
    }
  }
}
```

**Codex**（`%USERPROFILE%\.codex\config.toml`。待ち時間の既定は 60 秒で、布や組み立てには足りません）

```toml
[mcp_servers.houdini175]
command = "py"
args = ["-3.12", "-B", 'C:\path\to\houdini175-core-mcp-server\production\production_adapter.py']
cwd = 'C:\path\to\houdini175-core-mcp-server\production'
startup_timeout_sec = 30
tool_timeout_sec = 1800

[mcp_servers.houdini175.env]
BOUNDED_MCP_IMPORT_DIR = 'C:\path\to\io\import'
BOUNDED_MCP_EXPORT_DIR = 'C:\path\to\io\export'
```

`env` のフォルダーは先に作っておきます。使わないものは行ごと省けます。1 回のジョブはたいてい 4 分以内ですが、`assembly_controls_job` は Houdini を最大 5 回起動するので、待ち時間を長めにしています。

### Windows 以外、または Houdini のない PC で使う

サーバーは Python 3.12 以降だけで起動できます（Linux・macOS では `py -3.12` の代わりに `python3`）。見積り、髪・骨付け・画像との比較・服の検査など、Houdini を起動しないツールはそのまま使えます。Houdini を起動するツール（`*_job` と `inspect_assembly`）は、承認を聞く前に `houdini_unavailable` で断り、ジョブ枠は減りません。使えるかどうかは `server_status` の `houdini` と、ツールの説明の先頭に出ます。ジョブの実行には Windows と Houdini Core 17.5.460 が要ります。

### 新しい版にする・起動し直す

動いているサーバーは、起動したときのコードのまま動きます。新しい版にするには `git pull` のあとで、クライアントからサーバーを起動し直します（Claude Code は `/mcp` から再接続、Codex は新しいチャットを開くか再起動）。`server_status` の `code.changed_on_disk_since_start` が `true` なら、まだ古いサーバーです。Houdini を起動するジョブの枠（1 プロセス 6 回）も、起動し直すと戻ります。

### 試験

Houdini は要りません。

```powershell
cd production
py -3.12 -B -m unittest discover
```

### サーバー起動時の設定（環境変数、すべて任意）

AI のツール呼び出しからは変えられません。MCP クライアントの設定でサーバーを起動するときに指定します。

| 変数 | 内容 |
|---|---|
| `BOUNDED_MCP_IMPORT_DIR` | ジオメトリを読み込むフォルダ |
| `BOUNDED_MCP_EXPORT_DIR` | 書き出したファイルをコピーするフォルダ |
| `BOUNDED_MCP_GENERATOR_DIR` | `picture_generate` の画像・3Dモデルを `generator_setup.py` で入れたフォルダ（[準備](production/PICTURE_TO_3D.md)） |
| `BOUNDED_MCP_LOCAL_PAGES` | `0` にすると、レビュー画面（`127.0.0.1` だけで開くページ）を使いません |
| `BOUNDED_MCP_HDA_DIR` | 自分の HDA（.hda・.otl）のフォルダ |
| `BOUNDED_MCP_HIP_DIR` | 自分の HIP のフォルダ（元のファイルは変更しません） |
| `BOUNDED_MCP_IMPORT_DIR_CHOICES` など | `session_library` で切り替えてよいフォルダーを `名前=絶対パス` で `\|` 区切りに並べます（`_HIP_DIR_CHOICES`・`_HDA_DIR_CHOICES`・`_EXPORT_DIR_CHOICES` も同じ）。例：`shots=D:\work\shots\|props=D:\work\props` |
| `BOUNDED_MCP_LIBRARY_AUTO_APPROVE=1` | 上の一覧にあるフォルダーへの切り替えを承認画面なしで許可 |
| `BOUNDED_MCP_LABS_HDA` | SideFX Labs 17.5（リリース 1.232）の HDA ファイルの絶対パス（labs_* SOP を使うとき） |
| `BOUNDED_MCP_VEX_AUTO_APPROVE=1` | AI が書いた VEX を承認画面なしで実行 |
| `BOUNDED_MCP_HSCRIPT_AUTO_APPROVE=1` | HScript 式（node_ops）を承認画面なしで使う |
| `BOUNDED_MCP_HDA_AUTO_APPROVE=1` | コードやファイル参照を含む自分の HDA を承認画面なしで使う |
| `BOUNDED_MCP_HIP_AUTO_APPROVE=1` | コードを含む自分の HIP を承認画面なしで開く |
| `BOUNDED_MCP_OCL_DEVICETYPE=GPU` | 布・ソフトボディ・粒（Vellum）の OpenCL を GPU で動かす。CPU の OpenCL で失敗する PC（ログに `clBuildProgram` の失敗が出る）で使います |
| `BOUNDED_MCP_JOB_BUDGET` | 1つのサーバープロセスで Houdini を起動できる回数（1〜1000、未指定なら6）。起動時に一度だけ読み、AI からは変えられません |
| `BOUNDED_MCP_TOOL_TEXT` | `full` にすると、ツール一覧に説明と型定義の全文を載せます（約74万文字）。未指定なら短い一覧で、詳細は `tool_help` で読みます |
| `BOUNDED_MCP_REPLY` | `full` にすると、応答を短くせずに返します。未指定なら短い応答です |
| `BOUNDED_MCP_IDLE_TIMEOUT_SECONDS` | 何もしない時間がこの秒数（60〜604800）続いたらサーバーを終了。未指定なら、クライアントが接続を閉じるまで動き続けます |

自動承認は、誰もコードを読まずに実行することになります。信頼できる用途だけで使ってください。

Houdini を起動するジョブは、1つのサーバープロセスにつき6回までです（一覧・見積り・状態のツールは数えません。長い作業では、環境変数 `BOUNDED_MCP_JOB_BUDGET` で1〜1000に変えられます）。残りは `server_status` で確かめられ、使い切ったら MCP クライアントからサーバーを起動し直します。入力の誤りは、Houdini を起動する前に `error.data.path`（例：`parts[0].max_points`）で場所を示して拒否し、ジョブ枠は使いません。

## 確認済みの範囲

Houdini Core 17.5.460 / 同梱 Python 2.7.15 / Python 3.12 で確認しています。

- 単体・回帰試験 1377 件（Windows のジョブとパスを測る試験は、ほかの OS では飛ばします。`picture_generate` の1件、断られた理由の1件、絵の重ね合わせの1件は Linux だけで確認し、ほかは Windows の Python 3.12 ですべて合格。負荷の高い PC では `test_cli` と `test_local_page` が時間切れになることがあり、その場合は単独で実行します）
- 各機能は、追加のたびに実機の Core 17.5.460 でジョブを走らせ、保存したファイルを開き直して確かめています。`assembly_job` の骨・ウェイト・モーフ・表示の組み合わせ・FBX・GLB は、汎用の試験データ（Mixamo 風の骨名と cm 単位、骨のロール、既定外の捕捉領域を含む）と、手元の実際のキャラクターデータ（リポジトリには含めません）で確かめました。結果は [production/README.md](production/README.md) の各節に書いています。

## 注意

- 安全性の範囲と既知の制約は [production/SECURITY.md](production/SECURITY.md) にあります。特に、**サンドボックス内から起動すると標準 OBJ の読み戻しが失敗することがあります。**
- 布を軽くして解く `proxy_points` は、折り目の近くで辺の長さが変わることがあります。離れた布を縫い寄せたあとのすき間は、結果に出ません。対処は [production/LAYERED_CLOTH.md](production/LAYERED_CLOTH.md#注意点) にあります。
- 成果物は `production/runs/` に残ります。作品や個人のパスを含むことがあるので、公開や共有の前に中身を確認してください。

## リポジトリの構成

- `production/`：このサーバー本体（制作ジョブ版）
- ルートの `*.py` と `docs/`：以前の GUI 接続試作（起動中の Houdini に箱を作る実験）。実 GUI での動作は未検証で、既定で無効です。説明は [docs/GUI_PROTOTYPE.md](docs/GUI_PROTOTYPE.md)

## ライセンス

MIT（[LICENSE](LICENSE)）。Houdini とその SDK には適用されません。由来は [production/LICENSE-NOTICE.md](production/LICENSE-NOTICE.md) を見てください。
