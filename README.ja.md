# cad-to-usd-bridge（日本語の概要）

STEP アセンブリを OpenUSD に変換するツールです。目的は変換そのものではなく、**設計変更後の再取込で、制作側の編集（材質など）を正しい部品に残すこと**です。どの部品か確実に判断できない編集は、別の部品に付け替えず、保留して報告します。

正式な文書は英語です。詳細は [README.md](README.md) を見てください。

## 現状（v0.2 開発中）
- 生成した9組の改版データ（合成データ）で、別の部品に付いた編集 **0件**、維持 **46/47**、明示ID（AP242 UUID）付きで **13/13**（[結果](docs/evaluation/results.md)）。
- 確かめた編集の種類は材質・表示/非表示・位置（CAD 側の配置に足すずらし）です。いずれも別の部品に付いた編集は 0 件です。
- FreeCAD で作って書き出した6組の改版データでは、別の部品に付いた編集 **0件**、維持 **61/62**、保留しすぎ **1件**です（[結果](docs/evaluation/results-freecad.md)）。この評価で、削除した部品の名前を CAD が新しい部品に使い回すと誤継承が起きることが分かったので、照合ルールを修正しました（[ADR 0009](docs/adr/0009-unique-names-among-identical-parts.md)）。
- 商用 CAD の改版データでは**未検証**です（[既知の制約](docs/known-limitations.md)）。
- 変換のたびに [geometric-ir](https://github.com/moha358/geometric-ir) の文書（`*.ir.json`）を USD の隣に書き出します。USD の各プリムには対応する IR の ID を、各三角形には元の B-Rep の面の番号を記録します。geometric-ir で行った幾何の検査の結果は、`cad2usd locate` で USD のどのプリムのどの三角形に当たるかを確かめられます（[ADR 0010](docs/adr/0010-link-usd-to-geometric-ir.md)）。
- 保留された編集は `cad2usd held` で一覧・指定した部品へ戻す・破棄ができ、`cad2usd backups` で再取込前の状態に戻せます。

## 試し方
[pixi](https://pixi.sh) が必要です（Linux x86_64 / aarch64、macOS Apple Silicon）。

```sh
git clone https://github.com/moha358/cad-to-usd-bridge.git
cd cad-to-usd-bridge
pixi install
pixi run cad2usd update testdata/pairs/delete_middle/revA.step -p out/demo/model.usda
cp docs/guides/files/edits-example.usda out/demo/model.edits.usda
pixi run cad2usd update testdata/pairs/delete_middle/revB.step -p out/demo/model.usda --dry-run
```

手順と Blender での確認方法: [docs/guides/reimport-walkthrough.md](docs/guides/reimport-walkthrough.md)

## ライセンス
Apache-2.0。
