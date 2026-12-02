# v2 評価仕様・コマンド

## 判定

- Hardは課題・反復の全条件を真とする。1件でも偽なら候補棄却。不明・欠測・根拠なしは未評価（gateエラー）。
- Softは各項目を0〜4で採点（5つの課題固有アンカー必須）。項目平均/4、反復平均、課題を等重みで平均する。候補版の**課題内の各項目の反復平均**を元版以上に保つ。反復単位の非退行や未評価課題への一般化は保証しない。能力×難易度の層も診断する。必要に応じてHardに昇格する条件は別実験で固定する。
- 品質経路：全Hard通過、全Soft項目非退行、全計測資源ガード通過、全体Soft改善幅が `min_quality_delta` 以上（初期値0.02）。
- 効率経路：上記のHard・Soft非退行・資源ガードを満たしたうえで、事前指定した主指標が `min_efficiency_gain` 以上改善（初期値0.05）。両経路の一方でよい。主指標の適用対象を事前に固定し、課題ごとの平均値から相対削減率 `(baseline-candidate)/baseline` を計算、対象課題を等重みで平均する。元版0→候補0は改善0、元版0→正はガード違反。課題別資源増加は `max_regression` 以内（初期値0、揺らぎを許す場合は事前設定・理由記録）。
- 資源指標：`output_chars` は実際の文字列のUnicodeコードポイント数（空白、マークダウン等を含む。読み取り負担の代理であって、読解速度・推論費用ではない）。その他は実際の計測を提出：`output_tokens`、`total_tokens`、`wall_ms`、`tool_calls`、`cost`。同じ計測方法・範囲・トークナイザ・価格時点・環境・単位で比較する。キャッシュや並行負荷、ツール失敗も記録。欠測をゼロや推定時間で埋めない。無関係な短縮を避けるため成果物形式と意味保持をHardに置く。
- 飽和：全体または層で、満点の課題平均の割合が `ceiling_fraction` 以上（初期値0.8）、または改善可能上限 `1−基準Soft平均` が `min_quality_delta` 未満なら警告。項目別満点率も出力する。飽和で他条件未達かつ品質・効率改善がない場合は `needs_evaluator_review`。飽和は高品質の証明ではない。難しい課題や境界例、複合課題、誤りのある対照出力による識別力検証を**次の評価実験**に追加する。基準を下げない。
- `pilot_candidate` は数値条件のみ。`validation_pass` は独立性を申告した比較。`review_candidate` は独立ValidationとTestで同じ改善経路が通過（外部レビュー必要）。`rejected` は未達。独立性や計測根拠は提供記録であってプログラムが保証するものではない。

## 計画と分割

JSONの例（構造例。実行にはすべての分割・層に独立したケースが必要）。

```json
{
  "schema_version": 2,
  "evaluation_id": "experiment-2026-01",
  "evaluator_revision": "reviewed-v2-SHA",
  "environment": "model/version/settings/tools/harness identifier",
  "repeats": 3,
  "min_groups_per_stratum": 2,
  "min_quality_delta": 0.02,
  "min_efficiency_gain": 0.05,
  "ceiling_fraction": 0.8,
  "primary_metric": "output_chars",
  "metrics": {"output_chars": {"unit": "codepoints", "protocol": "entire raw answer", "max_regression": 0}},
  "required_strata": ["explain::basic"],
  "cases": [{"id": "tr-1", "group": "cause-and-source-family-a", "origin_id": "opaque-source-a", "split": "train", "ability": "explain", "difficulty": "basic", "prompt": "Complete task and evidence", "hard": {"meaning": "Preserve a named condition"}, "soft": {"clarity": ["0 absent", "1 serious gap", "2 partial", "3 minor gap", "4 exact completion"]}, "metrics": ["output_chars"]}]
}
```

`difficulty`: `basic/applied/advanced/adversarial`。`ability`: 対象スキル固有。`group`: 共有素材・失敗原因のファミリー。`origin_id`: 素材の由来を識別する匿名ID（変更して再利用しない）。層ごとに各分割に `min_groups_per_stratum` 以上の別groupを要求。能力の全組合せを一度に使う必要はない。独立評価では原則2群以上、3反復以上を計画し、資源不足ならpilotとして小さく開始する。`metrics`は課題単位で適用を固定し、主指標なしなら`primary_metric:null`。評価者が個別に採点する具体的アンカーを記す。

```sh
python scripts/optimizer_v2.py freeze --plan plan.json --baseline baseline --out frozen-v2
```

固定された評価器コード（v1補助関数を含む）・元版指紋・評価設定・各分割ハッシュ・被覆表をmanifestに記録。`frozen-v2/{train,validation,test}` は各々 `manifest.json` と `cases.json` を持つ。凍結担当はそれぞれ別の保管先に配布。編集担当にValidationとTestを渡さない。Testを同じ会話に書いた時点で未見とは言えない。最終評価では別担当が新しいTestを用意し、共有された永続的な試験台帳を管理する。ハッシュは改変検出であり秘密保持や署名ではない。

## 実行記録

`results.json` の形（1レコード例）。全ケース×両版×全反復を記録する。

```json
{
  "manifest_digest": "digest of manifest (canonical JSON)",
  "split": "validation",
  "mode": "pilot",
  "unseen_by_editor": false,
  "custody_evidence": "実行・採点・保管の実際の証跡",
  "runs": [{"case_id": "va-1", "variant": "baseline", "repeat": 1, "skill_sha256": "actual fingerprint", "environment": "same as plan", "execution_session": "observed session", "judge_session": "observed judge", "blind_judge": false, "reused_output": false, "output": "actual complete output", "hard": {"meaning": {"pass": true, "evidence": "actual passage"}}, "soft": {"clarity": {"score": 3, "evidence": "actual passage and reason"}}, "measurements": {"wall_ms": {"value": 1250, "unit": "ms", "protocol": "same harness", "evidence": "actual timestamp trace"}}}]
}
```

`manifest_digest` は `optimizer_v2.digest(optimizer.load(path))`。コードから計算する。独立時は全実行コンテキストが一意で、採点者が実行者と異なり、版名を伏せ、編集担当に評価データを見せず、既出回答を再利用しない。これを裏付ける証跡がなければpilot。測定値は`output_chars`以外、実測値と根拠・単位・プロトコルを提出する。集計は保存された出力と測定値による。

```sh
python scripts/optimizer_v2.py gate --bundle frozen-v2/validation --split validation --baseline baseline --candidate candidate --results val.json --out val-report.json
```

Test解禁は保管担当が独立Validation通過を再計算した後、実際の最終実行に先立って行う。台帳は削除せず、別の評価計画でも同じ素材ID/正規化入力を再解禁しない（意味的な類似は別担当が確認）。候補指紋の変更、Validation報告の改変、Test再解禁・再採点は拒否する。途中中断や誤採点でも再利用せず新しいTestを用意する。台帳を作り直すと保証は失われる。

```sh
python scripts/optimizer_v2.py release-test --bundle frozen-v2/test --baseline baseline --candidate candidate --validation-bundle frozen-v2/validation --validation-results val.json --validation-report val-report.json --ledger private/test-custody
python scripts/optimizer_v2.py gate --bundle frozen-v2/test --split test --baseline baseline --candidate candidate --results test.json --out test-report.json --validation-bundle frozen-v2/validation --validation-results val.json --validation-report val-report.json --ledger private/test-custody
```

## 実運用から学ぶ

1. 各許可済み作業の終了または修正後に、観測事実・期待・証跡・原因仮説を分ける。本人の訂正と観測された誤りを区別する。成功も保存する。機密や個人情報を含まない匿名化要約のみを作る。
2. `event.json` に以下を記す。全フィールド必須。真偽の自己申告は内容を自動で匿名化・監査するものではない。

```json
{"skill_id":"example", "skill_revision":"sha", "target":"skill", "kind":"correction", "source_id":"opaque-unique-id", "source_kind":"user_report", "observation":"要件の例外が回答から欠落", "expected":"例外を含める", "evidence":"匿名化した確認箇所", "hypothesis":"対象範囲を混同", "generalized_prompt":"合成素材の例外を保持して整理する依頼", "ability":"preserve", "difficulty":"applied", "group":"scope-family", "consent":true, "redacted":true, "visibility":"local"}
```

`target=skill/evaluator`, `kind=success/failure/correction`, `source_kind=observed/user_report/record`。`ingest` は許可と匿名化の申告を要求し、同一イベントを二重登録しない。原文ではなく匿名要約と素材由来を保存し、Train候補を生成する。別担当が意味・根拠を検証してrubricを作るまで課題として採用しない。`qualify-event` はそのレビューの結果を追記保存し、承認されたものだけ完全なTrainケースへ変換する。未確認・不適切な提案は `reject` と根拠を記録し、元のイベントを削除しない。既知の実行経験を独立Testに転用しない。

```sh
python scripts/optimizer_v2.py ingest --event event.json --ledger private/events
python scripts/optimizer_v2.py qualify-event --event-id EVENT_ID --ledger private/events --review event-review.json
python scripts/optimizer_v2.py review --report val-report.json --event-ledger private/events --out outer-review.json
python scripts/optimizer_v2.py audit-legacy --results old-results.json --out old-diagnostics.json
```

`event-review.json`: `decision` (`promote` または `reject`) と `review_evidence`。promote時は `case_id`、課題固有の `hard`、5アンカーの `soft`、`metrics` を追加。出力 `reviews/<event-id>.json` の `case` を次のTrain計画に取り込む（実行結果を確認するまで採用成功ではない）。

## 評価機構の評価

旧評価器のコード・判定・データを固定して保存。新しい評価規則は別バージョン・実験。旧／新に共通の制御ケースで意図した判定と退行がないかを検査する。`scripts/meta_regression.py` は既知の合成制御の橋渡しで、モデル品質測定や独立Testではない。期待ラベルは評価器の出力ではなくレビューされた要件から決め、次の改善前に固定する。独立採点・未見制御を実施しない限り、評価機構も暫定候補。
