# データ形式とコマンド

すべてUTF-8 JSON。`baseline/` と `candidate/` は完全な対象スキルのコピー。各版は `SKILL.md` を含む。ツールの一時ファイルを混ぜない。

## 1. plan.json

`repeats` は原則3（最低2）、`min_delta` は0より大きく1以下、`soft_weight` は0〜1。全3分割に1件以上必要。`group` は同じ素材・原因の課題を識別し、分割をまたがない。IDと各条件キーは一意。`hard` と `soft` は少なくとも1項目。Softは項目ごとに0〜4の意味を事前定義する。

```json
{
  "repeats": 3,
  "min_delta": 0.02,
  "soft_weight": 0.5,
  "cases": [
    {
      "id": "case-01", "group": "group-01", "split": "train",
      "prompt": "素材を含む完全な依頼文",
      "hard": {"meaning": "否定の範囲と条件を保存する"},
      "soft": {"clarity": "0:関係不明; 1:重大な誤読; 2:一部不明; 3:軽微な曖昧さ; 4:関係を明確に表す"}
    }
  ]
}
```
この例は1件分だけを示すため、そのままではfreezeできない。残りの分割を別の素材で用意する。事前に固定したケースを修正担当から隔離する。

```sh
python scripts/optimizer.py freeze --plan plan.json --baseline baseline --out frozen
python scripts/optimizer.py fingerprint candidate
```
`freeze` は既存の出力ディレクトリを上書きしない。各分割とそのSHA-256、基準版の指紋、評価設定を保存する。比較担当は固定ファイルを保持し、改変せずに利用する。

## 2. results.json

`mode`: `pilot` または `independent`。後者を選べるのは、実際に別のコンテキストで実行し、版名を知らない採点者で評価した場合だけ。`manifest_sha256` は `freeze` の出力、`skill_sha256` は `fingerprint` の出力。すべての課題について各版×各反復のレコードを記録する。`environment` はモデル名、バージョン、設定、ツール権限等を同じ書式で記録する。`output` に実際の出力、成果物の場合は保存先とハッシュ・採点対象箇所を記録する。各条件に採点根拠を付ける。未評価の実行や採点を数値で埋めない。

```json
{
  "mode": "pilot",
  "manifest_sha256": "<freezeで取得したSHA-256>",
  "runs": [
    {
      "case_id": "case-01", "variant": "baseline", "repeat": 1,
      "skill_sha256": "<基準版のSHA-256>",
      "environment": "モデル・設定・ツール条件",
      "execution_session": "実際に観測したセッションの識別子",
      "judge_session": "実際に観測した採点者の識別子",
      "blind_judge": false,
      "output": "実際の出力",
      "hard": {"meaning": {"pass": true, "evidence": "出力の該当箇所"}},
      "soft": {"clarity": {"score": 3, "evidence": "採点理由"}}
    }
  ]
}
```
この例は構造の説明で、実測値ではない。独立評価の場合、各実行セッションは全レコードで異なり、採点セッションは実行セッションとは異なる必要がある。IDと盲検フラグは自己申告なので証明にはならない。pilotでは同一セッションの再利用を許す。

## 3. 比較

```sh
python scripts/optimizer.py gate --frozen frozen --split validation --baseline baseline --candidate candidate --results validation-results.json --out validation-report.json
python scripts/optimizer.py gate --frozen frozen --split test --baseline baseline --candidate candidate --results test-results.json --validation-report validation-report.json --out test-report.json
```

`rejected`: 改善条件未達。`pilot_candidate`: 数値条件は満たすが独立評価未確認。`validation_pass`: 独立性を申告した検証で数値条件を満たした（Test未実施）。`review_candidate`: ValidationとTestの数値条件を満たし、独立性が申告されている。いずれも自動反映しない。入力の欠落、不正形式、異なる版、変更された固定データはエラーとして止める。

Testは編集に利用しない。Validation通過レポートを同じ候補のまま指定する。プログラムはテストデータの閲覧履歴を監視できないため、検証担当による管理が必要。

## 4. 実行記録

`python scripts/test_optimizer.py` で合成データによる判定ロジックの単体試験を行える。実際のスキル性能を測る試験ではない。GitHubやファイル管理へ保存する前に、権限・機密情報・対象範囲を確認する。
