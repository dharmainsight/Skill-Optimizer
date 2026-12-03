# Skill Optimizer

ChatGPTのスキルを実行経験から改善するメタスキル。内側の対象スキル改善を七覚支、外側の評価機構改善を八正道に対応させる独自の業務モデル。

## 使い方

Skillsに起動用ZIPを登録し、GitHub連携を利用可能にする。起動時に承認済みmainのSHAを固定する。既存の起動用ZIPは、mainへマージ後に最新版を読み込む。候補ZIPは未承認のmainを切り替えるものではない。

> Wakarimiを対象にSkill Optimizerで改善ループを3回実行し、評価、差分、採否を記録して。

- [起動手順](SKILL.md)、[二重改善ループ](references/runtime.md)、[v2評価仕様とコマンド](references/evaluation-v2.md)
- [実行記録から次の候補を選び、改善手順の新旧を比べる](references/search-policy.md)
- [Wakarimiの能力・難易度別Train課題集](references/wakarimi-bank.md)
- v1の再現：[旧実行手順](references/runtime-v1.md)、[旧評価規則](references/evaluation-rules.md)、[旧形式](references/data-format.md)、`scripts/optimizer.py`

## セッション間の継続管理

[管理対象レジストリ](registry.json) と [状態管理手順](references/session-continuity.md) に従う。各対象のチェックポイントを追記し、実行履歴・評価ID・成果物ハッシュ・未解決課題を次のセッションへ引き継ぐ。公開状態は専用ブランチ、機密を含む成果物は許可された制限付き保存先で管理する。`discover`、`resume`、`checkpoint`、`consolidate`、`prioritize`、`rollback` を実装。復元は提案のみで、自動マージや自動適用はしない。

## 検証

```sh
python -m unittest discover -s scripts -p 'test_*.py' -v
python scripts/meta_regression.py --out meta-report.json
```

v2は尺度飽和、品質維持型効率改善、能力・難易度被覆、最終試験の保管・解禁・再利用防止、運用イベント台帳、評価機構への改善提案を実装する。旧データ・判定は保持する。合成試験は実際のLLM性能や独立性を保証しない。承認・マージ・自動適用は別。個人情報・秘密・未公開の実行記録を公開リポジトリに保存しない。
