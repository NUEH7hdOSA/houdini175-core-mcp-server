# 1枚の絵から、多方向の絵と3Dモデルを作る（picture_generate）

`picture_generate` は、1枚の絵を渡すと次のどちらかを作ります。

- `make: "views"`：同じ被写体を別の向きから見た絵（最大6方向）と、それを横に並べたシート
- `make: "model"`：色のない閉じた3Dモデル（GLB と OBJ）

画像と3Dのモデルは、このPCのGPUで動きます。絵は外へ送りません。Houdini は起動せず、ジョブ枠も使いません。

## 準備（使用者が1回だけ）

NVIDIA の GPU と、空き容量26GBほど、Python 3.10〜3.13 が要ります。GPU のメモリは、配布元の説明では3Dに8GB以上、多方向の絵に約14GBです。絵の方は少ないメモリでも動くように分けて計算しますが、どこまで減るかはまだ測っていません。

```powershell
cd production
py -3.12 generator_setup.py D:\generator
```

- 片方だけなら `--parts views` か `--parts model` を付けます。RTX 50 シリーズでは `--torch cu128` を付けます。
- 終わったら、環境変数 `BOUNDED_MCP_GENERATOR_DIR` にそのフォルダーを指定してサーバーを起動し直します。
- ダウンロードするのはこの準備のときだけです。サーバーは何もダウンロードしません。フォルダーを消せば、すべて元に戻ります。
- 使えるかどうかは `server_status` の `generator`（短い応答では `picture_generate`）に出ます。

| 使うもの | 役割 | ライセンス |
|---|---|---|
| MV-Adapter | 1枚の絵から多方向の絵 | Apache 2.0 |
| Stable Diffusion XL base 1.0 | その土台の画像モデル | CreativeML Open RAIL++-M（禁止される用途の定めあり） |
| sdxl-vae-fp16-fix | 画像の復号 | MIT |
| TripoSG | 1枚の絵から3D | MIT |

重みはこのリポジトリに含みません。配布元の条件は変わることがあるので、公開や販売に使う前に確認してください。

## 絵の条件

PNG 1枚に、正面を向いた全身を1つだけ描きます。背景は単色か透明、影と文字はなし、高さは700ピクセル以上を勧めます。人物は腕を体から離します。シートを渡すときは、正面だけを切り出してください。

## 絵から色付きの3Dまで

1. 3Dにします。数分かかるので、`wait` 秒たつと `running` で返ります。`{"job": "<ID>", "wait": 240}` で続きを聞きます。

```json
{"make": "model", "picture": {"file": "figure.png", "sha256": "<SHA-256>"}, "height": 1.7}
```

2. `sop_graph_job` の `job_output`（`format: "obj"`）で読み、必要なら `sculpt` で直し、`uv_auto` で UV を付けます。
3. その GLB を `model` に渡して、形にぴったり合う6枚の絵を作ります。

```json
{"make": "views", "picture": {"file": "figure.png", "sha256": "<SHA-256>"},
 "model": {"job": "<ID>", "sha256": "<GLB の SHA-256>"}, "about": "a girl in a blue coat, short hair"}
```

4. 応答の `sheet` と `order` を、そのまま `paint` に書きます。読み込みフォルダーへ移す必要はありません。

```json
"paint": {"sheet": "job_<ID>_sheet.png", "order": "front_left_back_right_top_bottom"}
```

`model` を渡さなければ、形なしで絵だけを作ります。向きは `views` で変えられますが、学習に使われた `front_turn45_left_back_right_turn315` が最も安定します。

## 知っておくこと

- 背面など、絵にない場所は想像で作られます。続きを作る前に、使用者に見せてください。`seed` を変えると別の案になります。
- 3Dは三角形の1つのかたまりで、服と体は分かれません。顔や指を正確に作るときは、[法線の絵から作る手順](TURNAROUND.md)の方が向きます。作った絵と3Dは、その参考にできます。
- できるのは色の絵です。`turnaround_body` は法線の絵を読むので、色の絵は渡せません。
- 一度に1つだけ動きます。`{"job": "<ID>", "stop": true}` で止まり、サーバーを終えると一緒に終わります。
- GPU のメモリが足りないときは、ほかのアプリを閉じるか、`size` を512に、`detail` を8に下げます。
