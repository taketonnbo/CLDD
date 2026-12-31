# `cldd.yml` 設定仕様書

本ドキュメントは、CLDD（Collation-Driven Development / 校合駆動開発）開発基盤の設定ファイル `cldd.yml`（`schema_version: 1`）の全キー仕様・既定値・バリデーションルール・技術スタック別記述例を定義します。

---

## 1. 読み込み・パーサ方針

- 設定ローダーは `core/tools/cldd_config.py`（導入先では `.cldd/tools/cldd_config.py`）の `load_cldd_config(repo_root)` 関数を提供します。
- **外部依存最小化**: `PyYAML` がインストールされている環境では `yaml.safe_load` を優先利用し、未導入環境では標準ライブラリのみで構成された内蔵 YAML サブセットパーサへ自動フォールバックします（Python 3.9+ で追加インストール不要）。
- **未存在時のフォールバック**: リポジトリルートに `cldd.yml` が存在しない場合は、`ja` 既定値セットをフォールバック返却します（`_meta.loaded_from_file = False`）。
- **厳密バリデーション**: 未知キー、型不一致、必須項目の欠落、`schema_version != 1`、不正な正規表現（`requirement_id_pattern`）、重複カスタムゲート ID を検出した場合は `ClddConfigError` を送出します。

---

## 2. スキーマ全体構成

```yaml
schema_version: 1

project:
  name: "my-app"
  description: "Sample application"
  default_branch: "main"
  tech_stack: "Python / FastAPI"

spec:
  language: "ja" # "ja" | "en"
  root: "設計"
  canon_dir: "設計/原典"
  canon_draft_dir: "設計/原典_draft"
  canon_subdirs: ["共通", "機能要件"]
  basic_design_dir: "設計/基本設計"
  detailed_design_dir: "設計/詳細設計"
  spec_map: "設計/spec_map.json"
  requirement_id_pattern: "^CN-[A-Z0-9]{2,6}-(?:INV-)?[0-9]{3}$"
  link_check_targets: ["設計", ".agents", "README.md", "AGENTS.md"]

git:
  commit_types: ["feat", "fix", "docs", "style", "refactor", "test", "chore"]
  branch_types: ["feat", "fix", "docs", "style", "refactor", "test", "chore", "feature"]
  require_issue_number: true
  max_subject_length: 100
  worktree_dir: ".agent_worktrees"
  log_dir: ".agent_logs"

loop:
  max_parallel: 3
  max_impl_iterations: 10
  max_review_rounds: 5
  max_consecutive_same_failure: 3
  autonomous_mode: "epic_manual_merge" # "full_auto" | "epic_manual_merge"

gates:
  core:
    canon_guard:
      enabled: true
      options: []
    spec_sync:
      enabled: true
      options: []
    commit_messages:
      enabled: true
      options: []
  custom: []

github:
  merge_strategy: "merge" # "merge" | "squash" | "rebase"
  labels:
    epic: "epic"
    enhancement: "enhancement"
    bug: "bug"
    documentation: "documentation"
    areas: []
```

---

## 3. セクション別キー仕様

### 3.1 ルート

| キー | 型 | 必須 | 既定値 | 説明 |
| :--- | :--- | :---: | :--- | :--- |
| `schema_version` | `int` | 必須 | `1` | スキーマバージョン。現行サポート値は `1` のみ。 |

### 3.2 `project`

| キー | 型 | 必須 | 既定値 | 説明 |
| :--- | :--- | :---: | :--- | :--- |
| `project.name` | `str` | 任意 | リポジトリディレクトリ名 | プロジェクト表示名（空文字不可）。 |
| `project.description` | `str` | 任意 | `""` | プロジェクトの簡潔な説明。 |
| `project.default_branch` | `str` | 任意 | `"main"` | ベースブランチ名（`main` / `develop` 等）。 |
| `project.tech_stack` | `str` | 任意 | `""` | 利用技術スタックの任意メモ。 |

### 3.3 `spec`（仕様書構成と日英既定値比較）

| キー | 型 | `language: "ja"` 既定値 | `language: "en"` 既定値 | 説明 |
| :--- | :--- | :--- | :--- | :--- |
| `spec.language` | `"ja" \| "en"` | `"ja"` | `"en"` | 仕様書ディレクトリの言語プリセット。 |
| `spec.root` | `str` | `"設計"` | `"docs/specs"` | 仕様書ルートディレクトリ。 |
| `spec.canon_dir` | `str` | `"設計/原典"` | `"docs/specs/canon"` | 確定済み原典ディレクトリ（Read-Only 保護対象）。 |
| `spec.canon_draft_dir` | `str` | `"設計/原典_draft"` | `"docs/specs/canon_draft"` | 原典ドラフト・RFC 出力先ディレクトリ。 |
| `spec.canon_subdirs` | `list[str]` | `["共通", "機能要件"]` | `["common", "requirements"]` | 原典ディレクトリ直下で許可されるサブディレクトリ一覧。 |
| `spec.basic_design_dir` | `str` | `"設計/基本設計"` | `"docs/specs/basic_design"` | 基本設計（異本 / As-Is）ディレクトリ。 |
| `spec.detailed_design_dir` | `str` | `"設計/詳細設計"` | `"docs/specs/detailed_design"` | 詳細設計（異本 / As-Is）ディレクトリ。 |
| `spec.spec_map` | `str` | `"設計/spec_map.json"` | `"docs/specs/spec_map.json"` | コード⇔仕様書対応マップファイルのパス。 |
| `spec.requirement_id_pattern` | `str` (regex) | `"^CN-[A-Z0-9]{2,6}-(?:INV-)?[0-9]{3}$"` | 同左 | 原典の 3 桁要件 ID / 不変条件 ID の正規表現。 |
| `spec.link_check_targets` | `list[str]` | `[spec.root, ".agents", "README.md", "AGENTS.md"]` | 同左 | Markdown 相対リンク検証の対象パス一覧。 |

> **補足**: `spec.root` を独自値で上書きし、`spec.link_check_targets` を省略した場合は、`[spec.root, ".agents", "README.md", "AGENTS.md"]` として自動追従します。

### 3.4 `git`

| キー | 型 | 既定値 | 説明 |
| :--- | :--- | :--- | :--- |
| `git.commit_types` | `list[str]` | `["feat", "fix", "docs", "style", "refactor", "test", "chore"]` | Semantic Commit で許可する `<Type>` 一覧。 |
| `git.branch_types` | `list[str]` | `["feat", "fix", "docs", "style", "refactor", "test", "chore", "feature"]` | 作業ブランチ名で許可する `<Type>` 一覧。 |
| `git.require_issue_number` | `bool` | `true` | コミットメッセージに `#<Issue番号>` を必須とするか。 |
| `git.max_subject_length` | `int` (20〜300) | `100` | コミットメッセージ Subject の最大文字数。 |
| `git.worktree_dir` | `str` | `".agent_worktrees"` | 専用ワークツリーの配置ディレクトリ。 |
| `git.log_dir` | `str` | `".agent_logs"` | 検証結果 JSON・ループ状態ファイルの出力ディレクトリ。 |

### 3.5 `loop`

| キー | 型 | 既定値 | 説明 |
| :--- | :--- | :--- | :--- |
| `loop.max_parallel` | `int` (1〜10) | `3` | Epic 並列実行時の最大同時ワークツリー数。 |
| `loop.max_impl_iterations` | `int` (1〜100) | `10` | 単一 Issue 実装ループの最大反復回数。 |
| `loop.max_review_rounds` | `int` (1〜20) | `5` | PR レビュー指摘対応の最大往復回数。 |
| `loop.max_consecutive_same_failure` | `int` (1〜20) | `3` | 同一原因失敗による安全停止しきい値。 |
| `loop.autonomous_mode` | `"full_auto" \| "epic_manual_merge"` | `"epic_manual_merge"` | `full_auto` は最上位プロジェクトループで CI 全合格後にベースブランチへ自動マージ、`epic_manual_merge` は統合 PR 作成後に人間承認待ち。 |

### 3.6 `gates`

#### `gates.core`

内蔵コアゲート（`canon_guard`, `spec_sync`, `commit_messages`）の有効化と追加引数を指定します。bool 省略記法（例: `spec_sync: false`）またはマッピング形式を指定できます。

| キー | 型 | 既定値 | 説明 |
| :--- | :--- | :--- | :--- |
| `gates.core.<name>.enabled` | `bool` | `true` | コアゲートの有効／無効。 |
| `gates.core.<name>.options` | `list[str]` | `[]` | コア検証スクリプトへ渡す追加 CLI 引数。 |

#### `gates.custom[]`（技術固有プラグインゲート）

| キー | 型 | 必須 | 既定値 | 説明 |
| :--- | :--- | :---: | :--- | :--- |
| `id` | `str` | 必須 | — | ゲートの一意識別子（`--only-gate <ID>` で指定可能）。 |
| `name` | `str` | 任意 | `id` と同値 | レポート表示名。 |
| `command` | `str \| list[str]` | 必須 | — | 実行コマンド（文字列または引数配列）。 |
| `working_dir` | `str` | 任意 | `"."` | リポジトリルート基準の作業ディレクトリ。 |
| `env` | `dict[str, str]` | 任意 | `{}` | 該当カスタムゲートの子プロセスのみに適用する環境変数マップ（親環境・他ゲートへは漏れない）。キーは非空文字列（`=`・NUL 不可）、値は文字列（`""` 可）。 |
| `timeout_sec` | `int` (1〜86400) | 任意 | `300` | タイムアウト秒数（超過時はプロセスツリーごと終了）。 |
| `filter_arg` | `str` | 任意 | `""` | `--filter <EXPR>` 指定時にコマンドへ付与するテンプレート（`{filter}` プレースホルダ対応）。 |
| `when_changed` | `list[str]` | 任意 | `[]` | 変更ファイル glob 条件。空配列は常時実行。 |
| `skip_in_fast` | `bool` | 任意 | `false` | `--fast` 実行時にスキップするか（`--full` では無効化されない）。 |
| `required` | `bool` | 任意 | `true` | `true` の場合は失敗時に Verifier 全体を失敗（exit 1）とする。 |

### 3.7 `github`

| キー | 型 | 既定値 | 説明 |
| :--- | :--- | :--- | :--- |
| `github.merge_strategy` | `"merge" \| "squash" \| "rebase"` | `"merge"` | PR マージ方式。 |
| `github.labels.epic` | `str` | `"epic"` | Epic Issue 用ラベル。 |
| `github.labels.enhancement` | `str` | `"enhancement"` | 機能追加ラベル。 |
| `github.labels.bug` | `str` | `"bug"` | 不具合ラベル。 |
| `github.labels.documentation` | `str` | `"documentation"` | ドキュメントラベル。 |
| `github.labels.areas` | `list[str]` | `[]` | 領域ラベル一覧（例: `["area:api", "area:ui"]`）。 |

---

## 4. 技術スタック別 `gates.custom` 記述例

### 4.1 Node.js / TypeScript

```yaml
gates:
  custom:
    - id: "typecheck"
      name: "TypeScript Typecheck"
      command: "npm run typecheck"
      timeout_sec: 180
      when_changed: ["src/**", "tsconfig.json", "package.json"]
      skip_in_fast: false
      required: true
    - id: "lint"
      name: "ESLint"
      command: "npm run lint"
      timeout_sec: 180
      skip_in_fast: true
      required: true
    - id: "unit-test"
      name: "Vitest Unit Tests"
      command: "npm test -- --run"
      timeout_sec: 300
      filter_arg: "-t {filter}"
      skip_in_fast: false
      required: true
```

### 4.2 Python

```yaml
gates:
  custom:
    - id: "ruff"
      name: "Ruff Lint & Format Check"
      command: "ruff check ."
      timeout_sec: 120
      when_changed: ["**/*.py", "pyproject.toml"]
      skip_in_fast: false
      required: true
    - id: "pytest"
      name: "Pytest Suite"
      command: "python -m pytest"
      env:
        PYTHONUTF8: "1"
        APP_ENV: "test"
      timeout_sec: 300
      filter_arg: "-k {filter}"
      skip_in_fast: false
      required: true
```

### 4.3 Go

```yaml
gates:
  custom:
    - id: "vet"
      name: "Go Vet"
      command: "go vet ./..."
      timeout_sec: 120
      when_changed: ["**/*.go", "go.mod"]
      skip_in_fast: false
      required: true
    - id: "go-test"
      name: "Go Test (Race)"
      command: "go test -race ./..."
      timeout_sec: 300
      filter_arg: "-run {filter}"
      skip_in_fast: false
      required: true
```

### 4.4 .NET (C#)

```yaml
gates:
  custom:
    - id: "dotnet-build"
      name: "Isolated .NET Build"
      command: "dotnet build MyApp.sln -p:UseArtifactsOutput=true -p:ArtifactsPath=.agent_build --warnaserror"
      timeout_sec: 300
      when_changed: ["**/*.cs", "**/*.csproj", "*.sln"]
      skip_in_fast: false
      required: true
    - id: "dotnet-test"
      name: ".NET Unit Tests"
      command: "dotnet test MyApp.sln --no-build -p:UseArtifactsOutput=true -p:ArtifactsPath=.agent_build"
      timeout_sec: 300
      filter_arg: "--filter {filter}"
      skip_in_fast: false
      required: true
```

### 4.5 ラチェット方式ベースラインパターン（既存リポジトリ段階導入向け）

既存のコードベースへ CLDD を後付け導入する際、アーキテクチャ境界チェック・API/仕様対応チェック・ライセンス同期チェック等のカスタムゲートでは、既存違反が 0 件になるまでゲートを有効化できないジレンマが生じます。この場合は **ラチェット方式ベースライン**（既存分のみ許容し、新規追加・悪化をブロックして段階的に 0 件へ引き締める方式）を採用します。

#### 運用原則

- **既存分許容・悪化ブロック**: ベースライン JSON に記録された `(file, rule_id)` ごとの `count` および `total_violations` を上限とし、新規エントリまたは件数増加を終了コード `1` でブロックします。
- **段階的縮小（無断水増し禁止）**: 既存違反が解消された場合のみベースラインを縮小します。上限の引き上げ・新規許容追加は人間の明示合意がない限り禁止です（`cldd_loop_rules.md` Section 2 準拠）。
- **推奨 CLI オプション**:
  - 通常実行（既定モード／必要に応じて `--baseline <path>` 指定）: ベースライン比較で新規・増加違反のみ失敗させる（`gates.custom` から常時実行）。
  - `--strict-all`: ベースラインを無視し、既存分を含む全違反が 0 件でなければ失敗させる（定期監査・完了判定向け）。
  - `--update-baseline`: 現在の検出結果でベースライン JSON を再生成する（縮小時の利用を基本とし、悪化方向の更新は既定で拒否または人間の明示確認を必須とする）。

#### 最小ベースライン JSON スキーマ例

```json
{
  "schema_version": "1.0",
  "description": "既存違反ベースライン（ラチェット管理用）。新規・増加違反をブロックし、是正に合わせて段階的に縮小する。",
  "total_violations": 2,
  "entries": [
    {
      "file": "src/presentation/main_handler.py",
      "rule_id": "LAYER_BOUNDARY_VIOLATION",
      "count": 2
    }
  ]
}
```

#### `gates.custom` 登録例

```yaml
gates:
  custom:
    - id: "architecture-check"
      name: "Architecture Boundary Check (Ratchet)"
      command: ["python", "tools/check_architecture.py", "--baseline", "tools/architecture_baseline.json"]
      timeout_sec: 120
      when_changed: ["src/**", "tools/check_architecture.py", "tools/architecture_baseline.json"]
      skip_in_fast: false
      required: true
```

---

## 5. 汎用 Verifier（`verify_loop.py`）実行仕様

`core/tools/verify_loop.py`（導入先では `.cldd/tools/verify_loop.py`）は、`cldd.yml` を読み込み、内蔵コアゲートとカスタムプラグインゲートを統一実行します。

### 5.1 実行順序とゲート種別

1. **内蔵コアゲート (`gates.core`)**:
   - `canon-guard`（`check_canon_guard.py`）: 原典ディレクトリの無断改変検知。`--full` または原典ファイル変更時は `--validate` を併用。Verifier 保護のため、以下を機械的に強制する：
     - `--full` モードでは `gates.core.canon_guard.enabled: false` による無効化を禁止し、即座に `FAILED` とする。
     - `gates.core.canon_guard.options` はホワイトリスト方式（`--validate` のみ許可）とし、`--allow-canon-edit`・`--base`・`--config`・`--repo-root`・`--canon-dir`・`--files`・`--committed-only` 等の未許可オプション指定は即座に `FAILED` として拒否する。
     - サブプロセス環境から `CLDD_HUMAN_CANON_APPROVAL` を大文字・小文字非区別で自動除去し、返却 JSON の `strict_guard_enforced`・`resolved_base_commit`・`canon_dir` を二重照合する。
     - 構造化 JSON レポートのトップレベル `canon_guard_evidence` に厳格実行証跡（`executed`, `strict_mode`, `allow_canon_edit`, `diff_executed`, `validate_executed`, `changed_canon_count`, `unauthorized_canon_edit`, `passed`）を出力する。
   - `spec-sync`（`check_spec_sync.py --strict`）: `spec_map.json` による主要仕様書同期チェック。`--full` または `spec.link_check_targets` 配下の変更時は `--validate`（`spec_map.json`・任意 `toc.yml`・Markdown 相対リンク検証）を併用。
   - `commit-messages`（`check_commit_messages.py`）: `base..HEAD` の全コミットに対する規約検証。
2. **カスタムプラグインゲート (`gates.custom[]`)**:
   - `cldd.yml` に定義された順序で各ゲートを実行。
   - `command` が `list[str]` の場合は直接実行（`shell=False`）、`str` の場合はシェル経由（`shell=True`）で実行。
   - `timeout_sec` 超過時は Windows（`taskkill /T /F`）／POSIX（プロセスグループ `SIGTERM` → `SIGKILL`）でプロセスツリーごと確実に終了。
   - `required: true` の失敗・タイムアウトは Verifier 全体を失敗（終了コード `1`）、`required: false` は警告（`WARN`）扱い。

### 5.2 主な CLI オプションとモード挙動

| オプション | 説明 |
| :--- | :--- |
| `--full` | 最終完了ゲートモード。`--only-gate`・`--filter` の併用を禁止し、`skip_in_fast`・`when_changed` を無視して全有効コアゲートと全カスタムゲートを実行する。 |
| `--fast` | 高速イテレーションモード。`skip_in_fast: true` のカスタムゲートおよび `when_changed` 不一致ゲートをスキップする。 |
| `--base <REF>` | 比較元ベースブランチ／コミット（既定: `project.default_branch`）。 |
| `--prefer-origin-base` | 比較元解決時にローカルより `origin/<base>` を優先する（Git worktree 内では自動有効）。 |
| `--fetch-base` | 比較元解決前に `git fetch origin <base>` を実行して最新化する。 |
| `--filter <EXPR>` | `filter_arg` を持つカスタムゲートへ絞り込み引数を差し込む（`--full` と併用不可）。 |
| `--only-gate <ID>` | 指定ゲート ID のみ実行する（複数回指定／カンマ区切り可、`--full` と併用不可）。 |
| `--json-out <PATH>` / `--json` | 構造化 JSON レポートをファイル出力または標準出力する。 |
| `--no-lock` / `--lock-timeout <SEC>` | 並列ワークツリー間のファイルロック（`<main_repo>/<git.log_dir>/verify_loop.lock`）を制御する。 |
