# cad-to-usd-bridge（日本語の概要）

STEP アセンブリを OpenUSD に変換するツールです。目的は変換そのものではなく、**設計変更後の再取込で、制作側の編集（材質など）を正しい部品に残すこと**です。どの部品か確実に判断できない編集は、別の部品に付け替えず、保留して報告します。

正式な文書は英語です。詳細は [README.md](README.md) を見てください。

## 現状（v0.2 開発中）
- 生成した9組の改版データ（合成データ）で、別の部品に付いた編集 **0件**、維持 **46/47**、明示ID（AP242 UUID）付きで **13/13**（[結果](docs/evaluation/results.md)）。
- 実際の CAD の改版データでは**未検証**です。確かめた編集の種類は材質だけです（[既知の制約](docs/known-limitations.md)）。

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
