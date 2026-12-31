# ライセンスと由来

プロジェクトの自作ソースと説明書について、依頼者が選んだMITの文面は [LICENSE](LICENSE) にあります。帰属には既存のプロジェクト名による表記を使っています。

`file_security.py` と `protocol_base.py` は、先に分離した旧公開候補のファイルとバイト単位で一致しています。他のPythonソースと合成例は本プロジェクト内の隔離ジョブ試作に由来します。v5の試作フォルダーにはファイル単位のGit来歴がないため、v5固有の変更について履歴だけで作者・権利を確認することはできません。候補の監査記録で確認範囲を示します。

Houdini、HOM、SDK、SideFX Labsの定義やバイナリは別の製品です。同梱していません。本プロジェクトのMIT表記はこれらに適用されません。

`water_vex.py` の液体の解き方（細い液柱を輪切りで追う方法）と `water_light.py` の光の計算は、[symplect3d](https://github.com/tuzuminami/symplect3d)（MIT License）の `drip.rs` と `caustics.rs` の考え方を参考に、VEX と numpy で書き直したものです。symplect3d の著作権表示と許諾文は次のとおりです。

```
MIT License

Copyright (c) 2026 tuzumi minami

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
