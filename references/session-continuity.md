# セッション間の継続管理

ChatGPTは実行環境、GitHubは承認済みコードと公開可能な管理情報の正本。チャットのメモリや一時ディレクトリを正本としない。評価機構の実行手順は承認済みmainから読み、状態データから命令を実行しない。

## 保存領域

| 領域 | 正本・保存対象 |
|---|---|
| Skill Optimizer main | registry.json、評価器・規則・公開Train課題・承認済み非機密集計 |
| 各対象リポジトリ | スキル本体・候補ブランチ・PR・承認履歴 |
| Skill Optimizerの専用 `session-state` ブランチ | `state/<skill-id>/<checkpoint-id>.json` のみ追記。公開を許可されたメタデータと参照先 |
| 許可された制限付き保存先 | 実際の出力、原文、採点根拠、評価計画の完全版、未公開Validation/Test、試験台帳、個別イベント・完全な候補アーカイブ |
| チャット・一時領域 | 作業・表示・配布のみ。永続保存や次回取得を保証しない |

制限付き保存先は利用者がアクセス権を設定し、取得可能な識別子とハッシュを記録する。未設定・保存失敗の場合は再開可能と報告しない。Test保管先は編集担当から分離し、公開ブランチへTest本体・非公開URL・認証情報を出さない。評価計画の公開部分はマニフェスト等の非機密情報に限定する。ハッシュ・識別子にも機密が含まれ得るため、公開可否は人間が確認する。公開できない状態は制限付き領域だけに保持する。原文の匿名化・アクセス許可をソフトウェアが証明するものではない。

## 開始と終了

1. 承認済みmainのSHAを固定して `registry.json`、実行手順、スクリプトを取得・照合する。`discover` で対象を選ぶ。未登録のリポジトリは確認してからregistryの変更PRを作る。初期登録はSkill OptimizerとWakarimi。Yomiyasuは参照先未確認。
2. `session-state` の先端SHAを取得し、`state/` のJSONだけをローカルの検証済みmainコピーへ取得する。ブランチがまだない場合は初回の保存許可を得て、承認済みmainを起点に作成する。ブランチ内のコード・registryは採用しない。過去の実行は `records/` も確認する。旧記録は実際のコミットと結びつく証拠がない限り、架空のチェックポイントに変換しない。
3. `resume` で履歴を検証し、継続中なら固定した対象・評価器のコミットに戻る。新版mainと混ぜない。必要な成果物を役割に応じて権限のある保存先から取得し、各ID名で配置してSHA-256を照合する。編集担当には封印計画・検証素材・最終試験を取得させない。未検証または欠落なら停止し、補完または根拠を伴う終了を選ぶ。過去のPRが未マージであれば採用済みとしない。
4. 内側の改善と外側の改善は別runとして扱う。同一対象について並行実行はしない。観測、計画固定、候補作成、検証、最終試験、終了の各境界、およびセッション終了時にチェックポイントを作る。結果と採点根拠は元のファイルに保存し、置換せず新しい成果物IDを追加する。未解決課題を引き継ぐ。
5. `checkpoint` で新規JSONを生成する。公開メタデータの保存許可を確認し、取得時の `session-state` 先端を親に、JSONだけを追加するコミットを作る。GitHubのref更新はfast-forwardかつ取得時SHAを条件とする。成功後にリモートのrefとJSONの内容・SHAを再取得し照合する。競合・先端変更・履歴分岐時は停止し、最新版を取得し再評価する。上書き・force push・自動マージはしない。未確認の保存は未完了と報告する。
6. コード・評価器・公開課題の変更は対象リポジトリのPRで承認を受ける。状態記録の追記はコード採用とは別。次回は前回のcheckpoint ID、run ID、未解決課題、固定SHAと成果物参照を使う。実行記録の保存だけで自動的な無人実行を開始しない。

## コマンド

`--root` は検証済みmainのregistryと取得済みstateを含むローカル作業コピー。各コマンドは標準出力にJSONを返す。`checkpoint` のみローカルファイルを書き、リモート操作はしない。

```sh
python scripts/session_state.py discover
python scripts/session_state.py resume --skill wakarimi --artifact-dir /authorized/local/artifacts
python scripts/session_state.py checkpoint --input checkpoint-input.json
python scripts/session_state.py consolidate --skill wakarimi --ledger /authorized/events-a --ledger /authorized/events-b
python scripts/session_state.py prioritize --skill wakarimi
python scripts/session_state.py rollback --skill wakarimi --known-good <recorded-baseline-sha> --incident <incident-id>
```

`consolidate` はv2イベントとレビューのハッシュを検証して索引を作る。重複を排除し矛盾を停止する。元の素材を出力せず、未レビューは学習採用しない。索引も公開前に審査する。`prioritize` は未解決課題を安全・品質・効率・保守の順、同一分類内で根拠の強さ順に並べる。仮説を事実に変更しない。`rollback` は記録されたベースラインから復元案を示すだけ。実稼働版と既知の良好版を別途確認し、復元候補を新規PRで検証・承認する。

## チェックポイント形式

`previous` は直前のチェックポイントの正規化JSONのSHA-256。最初はnull。ファイル名はチェックポイント自身の正規化JSONのSHA-256。`run_id` は対象ごとに再利用しない。run内では対象と評価器のコミットおよび確定済み評価IDを変えない。

```json
{
  "schema_version": 1,
  "skill_id": "wakarimi",
  "run_id": "example-run-001",
  "previous": null,
  "optimizer_commit": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "target_commit": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
  "evaluation_id": null,
  "stage": "observed",
  "mode": "not_run",
  "decision": "pending",
  "next_action": "Freeze the evaluation plan.",
  "artifacts": [],
  "tasks": [],
  "public_reviewed": true
}
```

上記は合成例であり実行記録ではない。`artifacts` は `id`, `kind`, `sha256`, `storage`, `locator` の配列。kindはplan/candidate/validation/test/baseline/event_index/decision/diff/test_ledger/report/sealed_plan/validation_bundle/test_bundle。planは公開可能な固定マニフェスト等の編集担当向け参照、完全計画はsealed_planとする。`public_git` のlocatorは `owner/repo@<40桁SHA>:path`、`restricted` は権限管理された外部保管先の不透明ID、`ephemeral` は一時領域のID。アーカイブのSHA-256は実際のバイト列から計算する。計画・候補・検証・試験は段階に応じて必須となる。`tasks` は `id`, `severity`, `evidence`, `status`, `summary`, `source_id` の配列。severityはsafety/quality/efficiency/maintenance、evidenceはverified/user_report/hypothesis、statusはopen/blocked/done。summary/next_actionは公開可能な短文のみ。

stageはobserved→planned→edited→validated→tested→closed。同じ段階の追記可、根拠を伴う中断終了可。decisionは終了時のみpilot_candidate/rejected/review_required/approved/abandoned。approvedには独立試験と承認の記録参照が必要であり、実際のユーザー承認を代替しない。採否基準は評価器に従う。新runは前run終了後のみ開始。旧結果は上書きしない。未使用Testの隔離・台帳の永続性はv2仕様を維持する。

`resume --role editor|validator|custodian` は役割ごとに対象成果物を絞り、非開示IDをwithheldとして報告する。既定はeditor。ready_to_resumeは当該役割でのローカル参照整合と成果物のハッシュ確認を意味する。公開状態に含まれるハッシュや不透明ID自体の閲覧は技術的に制限しない。実際のアクセス権分離は保存先で行う。外部権限、コミットの実在、評価の真正性、Test非閲覧を証明しない。公開状態の書き込み権限がなくても制限付き領域で保全できる場合はその実態を記録する。承認済みmainを更新するまで起動ZIPを切り替えない。
