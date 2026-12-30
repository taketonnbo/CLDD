# CLDD (Collation-Driven Development / 校合駆動開発)

[![CI](https://github.com/taketonnbo/CLDD/actions/workflows/ci.yml/badge.svg)](https://github.com/taketonnbo/CLDD/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](https://www.python.org/)

**CLDD（Collation-Driven Development / 校合駆動開発）** は、AI エージェントとの協働開発において **人間の認知負荷を減らしつつ仕様品質と自律開発ループの再現性を担保する** ための、技術スタック非依存・OS 非依存の開発基盤フレームワークです。

> **核心原則**: 「仕様書とソースコードの直接比較」ではなく、人間が確定する **原典（Canon / To-Be / Read-Only）** とエージェントが実コードと自動同期する **異本（Variant / As-Is）** の **校合（Collation）** によって、機能追加・不具合検出・逆輸入（Vibe-to-Canon）を駆動します。

---

## ドキュメント / Wiki

- **[GitHub Wiki（Home）](https://github.com/taketonnbo/CLDD/wiki)**
  - [CLDD の概要・思想](https://github.com/taketonnbo/CLDD/wiki/CLDD-Overview): 3 層構造、3 桁要件 ID、4 分類校合、3 階層自律開発ループの解説
  - [クイックガイド（導入・運用）](https://github.com/taketonnbo/CLDD/wiki/Quick-Guide): 導入手順、`Autonomous mode` の違い、`cldd.yml` 設定例、CLI チートシート
  - [ルール・スキル・ツール一覧](https://github.com/taketonnbo/CLDD/wiki/Rules-and-Skills): 全 6 ルール・全 16 スキル・全 10 ツールのリファレンス
- **[`cldd.yml` 設定仕様書](docs/cldd_yml_spec.md)**: 全設定キー・日英既定値比較表・技術スタック別 `gates.custom` 例・Verifier 実行仕様

---

## 主な特徴

- **3 層構造と権限分離**: 確定済み原典（Read-Only）を機械保護しつつ、異本（基本設計・詳細設計）を実コードの写し鏡として自動同期。
- **日英バイリンガル仕様書構成 (`cldd.yml` 駆動)**: 日本語構成（`設計/原典/`・`設計/基本設計/`・`設計/詳細設計/`）および英語構成（`docs/specs/canon/`・`docs/specs/basic_design/`・`docs/specs/detailed_design/`）を単一設定ファイル `cldd.yml` で切替可能（詳細: [docs/cldd_yml_spec.md](docs/cldd_yml_spec.md)）。
- **技術スタック・OS 非依存**: Python 3.9+ 標準ライブラリのみで動作（`PyYAML` 任意）。Java / JavaScript / TypeScript / Python / Go / .NET 等、CLI 実行可能な任意のビルド・テスト・Lint を `cldd.yml` の `gates.custom` へプラグイン登録可能。
- **Core / プロジェクト固有の安全な分離更新**: `init_project.py --update` と `.cldd/manifest.json` により、プロジェクト固有ファイル（`cldd.yml`, `AGENTS.md`, `.agents/rules/project_rules.md`, 仕様書群）を上書きせず Core のみ安全にアップデート可能。

---

## 前提環境 (Prerequisites)

- **Python**: `3.9` 以上（標準ライブラリのみで動作。`PyYAML` が導入されている場合は自動で優先利用）
- **Git**: `2.20` 以上（`git worktree` 対応）
- **GitHub CLI (`gh`)**: Issue / PR / Sub-issues / レビュー連携に使用（認証済み: `gh auth status`）
- **OS**: Windows / Linux / macOS クロスプラットフォーム対応

---

## クイックスタート（導入〜運用の最短 4 ステップ）

1. **対象リポジトリへ導入（`init_project.py`）**: CLDD を導入先リポジトリの**外側**へクローンし、`init_project.py --target <導入先パス>` を実行します。
2. **固有設定の調整（`cldd.yml` / `.agents/rules/project_rules.md`）**: `cldd.yml` の `gates.custom` にプロジェクトのビルド・Lint・テストコマンドを登録し、技術固有規約を `project_rules.md` に記載します。
3. **確定済み原典の配置と整合検証**: `spec.canon_dir`（日本語: `設計/原典/`、英語: `docs/specs/canon/`）に原典を配置し、`python .cldd/tools/check_canon_guard.py --validate` で整合性を検証します。
4. **自律開発ループの実行**: 規模に応じて `run-dev-loop`（単一 Issue）・`run-epic-loop`（Epic 単位）・`run-project-loop`（原典完了後の一気通貫構築）を実行します。

詳細な手順・`Autonomous mode`（`epic_manual_merge` / `full_auto`）の比較は [クイックガイド（Wiki）](https://github.com/taketonnbo/CLDD/wiki/Quick-Guide) を参照してください。

---

## リポジトリ構成

```text
CLDD/
├── LICENSE                     # MIT License
├── init_project.py             # 対象リポジトリへの導入・Core 同期 CLI
├── docs/
│   └── cldd_yml_spec.md        # cldd.yml 設定スキーマ仕様書
├── core/
│   ├── rules/                  # CLDD 共通運用ルール（全 6 ファイル → .agents/rules/）
│   ├── skills/                 # CLDD・開発ループ共通スキル（全 16 スキル → .agents/skills/）
│   ├── tools/                  # 汎用設定ローダー・検証・ループ運用ツール（全 10 ツール → .cldd/tools/）
│   └── templates/              # 導入先向けテンプレート（common / ja / en）
└── tests/                      # クロスプラットフォーム単体テスト・移植性検証
```

---

## 導入手順（`init_project.py`）

### 1. 新規導入（初期セットアップ）

対話モードまたは非対話モードで任意の対象リポジトリへ CLDD を導入できます。

```bash
# 対話モード
python init_project.py --target /path/to/your-repo

# 非対話モード（日本語仕様書構成・ベースブランチ main）
python init_project.py \
  --target /path/to/your-repo \
  --name my-app \
  --lang ja \
  --base-branch main \
  --autonomous-mode epic_manual_merge \
  --non-interactive

# 非対話モード（英語仕様書構成・ドライラン確認）
python init_project.py \
  --target /path/to/your-repo \
  --name my-app \
  --lang en \
  --base-branch develop \
  --non-interactive \
  --dry-run
```

> **Windows / Git Bash 利用時の注意**: `/path/to/your-repo` はプレースホルダーです。実際の導入先パス（例: `"C:\Users\<user>\repos\my-app"`）を指定してください。`init_project.py` はファイルコピー方式のため、導入先リポジトリに CLDD のリモート接続は残りません。

導入時に生成・配置される主なファイル：
- **Core 管理領域（`--update` 同期対象）**: `.cldd/tools/**`, `.agents/rules/cldd_*.md`, `.agents/skills/**`, `.cldd/manifest.json`
- **プロジェクト固有領域（`--update` で上書きされない）**: `cldd.yml`, `AGENTS.md`, `.agents/rules/project_rules.md`, 仕様書スケルトン（`設計/**` または `docs/specs/**`）
- **`.gitignore` 追記**: `.agent_worktrees/`, `.agent_logs/`（既存エントリを壊さず非破壊追記）

### 2. Core のアップデート同期（`--update`）

CLDD 本体側のルール・スキル・ツールが更新された場合、`--update` オプションで Core 管理ファイルのみを安全に追従同期できます。

```bash
# 変更内容を事前確認（ドライラン）
python init_project.py --target /path/to/your-repo --update --dry-run

# Core 管理ファイルのみ最新化（ローカル改変のある Core ファイルは自動保護）
python init_project.py --target /path/to/your-repo --update

# ローカル改変された Core ファイルも強制同期する場合（※プロジェクト固有ファイルは保護維持）
python init_project.py --target /path/to/your-repo --update --force
```

---

## 共通ルール一覧（`core/rules/`・全 6 ファイル）

導入先では `.agents/rules/cldd_*.md` として配置され、プロジェクト固有ルール（`.agents/rules/project_rules.md`）と組み合わせて運用します。

| ファイル | 概要 |
| :--- | :--- |
| [core/rules/cldd_rules.md](core/rules/cldd_rules.md) | CLDD 3 層構造、原典 Read-Only 権限分離、3 桁要件 ID 規約、粒度判定 3 試験、異本作成基準 |
| [core/rules/cldd_loop_rules.md](core/rules/cldd_loop_rules.md) | 3 階層自律開発ループ（Project / Epic / Dev）の Verifier 保護、停止条件、専用ワークツリー、独立レビュー、`full_auto` 運用 |
| [core/rules/cldd_branch_rules.md](core/rules/cldd_branch_rules.md) | `cldd.yml` の `project.default_branch` 基準のブランチ命名・派生元・Epic 統合ブランチ・マージフロー |
| [core/rules/cldd_git_rules.md](core/rules/cldd_git_rules.md) | Semantic Commit 規約、分割コミット粒度、`.gitignore` 保護、コミット前チェック |
| [core/rules/cldd_issue_pr_rules.md](core/rules/cldd_issue_pr_rules.md) | Issue 5 セクション必須構成、ラベル運用、GitHub Sub-issues 紐づけ、PR 規約、レビュー重要度 4 段階、`gh` UTF-8 規約 |
| [core/rules/cldd_ui_spec_rules.md](core/rules/cldd_ui_spec_rules.md) | UI を持つプロジェクト向け（任意適用）の画面設計 UI 仕様書・デザイントークン・状態表現・Mermaid 規約 |

---

## 共通スキル一覧（`core/skills/`・全 16 スキル）

導入先では `.agents/skills/<skill-name>/SKILL.md` として配置されます。

### CLDD 仕様管理系（6 スキル）

| スキル | 説明 |
| :--- | :--- |
| [collate-specs](core/skills/collate-specs/SKILL.md) | As-Is 同期 → 独立コンテキストによる原典 vs 異本 4 分類校合 → 原因層切り分け |
| [sync-specs](core/skills/sync-specs/SKILL.md) | 実コードと異本仕様書（As-Is）の乖離検出・直接書き換え同期（原典は保護） |
| [distill-canon](core/skills/distill-canon/SKILL.md) | 異本から原典ドラフト／改定 RFC を `spec.canon_draft_dir` へ蒸留抽出（日英標準テンプレート同梱） |
| [create-functional-spec](core/skills/create-functional-spec/SKILL.md) | 原典 `<AREA>` と 1 対 1 対応する機能仕様書（異本 / As-Is）作成テンプレート |
| [create-detailed-design](core/skills/create-detailed-design/SKILL.md) | 3 種別（機能別・アーキテクチャ・非機能）詳細設計書・フローチャート／シーケンス図テンプレート |
| [create-ui-spec](core/skills/create-ui-spec/SKILL.md) | 任意 UI フレームワーク向けの画面設計 UI 仕様書（3 分類・6 セクション）テンプレート |

### GitHub Issue / PR・自律開発ループ系（10 スキル）

| スキル | 説明 |
| :--- | :--- |
| [run-project-loop](core/skills/run-project-loop/SKILL.md) | 原典完了後からロードマップ策定・Epic/Issue 起票・自動マージ・中間／最終校合までを一気通貫推進する最上位ループ（Project Loop） |
| [run-epic-loop](core/skills/run-epic-loop/SKILL.md) | Epic 配下の複数子 Issue を依存・並列制御して完遂する外側ループ（Outer Loop） |
| [run-dev-loop](core/skills/run-dev-loop/SKILL.md) | 単一 Issue 向け自律開発ループ（Inner Loop：実装〜独立レビュー収束〜振り返り） |
| [generate-detailed-issue](core/skills/generate-detailed-issue/SKILL.md) | 事前調査・5 セクション構成・ラベル確認・GitHub Sub-issues 紐づけを含む Issue 作成・更新 |
| [create-pr-from-issue](core/skills/create-pr-from-issue/SKILL.md) | Issue 把握・実装・`verify_loop.py --full` 検証・分割コミット・セルフレビュー・PR 作成 |
| [review-pr](core/skills/review-pr/SKILL.md) | 独立コンテキストによる GitHub PR レビュー・セルフレビュー・インラインコメント投稿 |
| [address-pr-review](core/skills/address-pr-review/SKILL.md) | PR 指摘取得・妥当性判定・修正・検証・分割 Push・各コメント個別返信 |
| [close-completed-issues](core/skills/close-completed-issues/SKILL.md) | オープン Issue 監査・完了済み通常 Issue クローズ・Epic 進捗最新化（[audit_open_issues.py](core/skills/close-completed-issues/scripts/audit_open_issues.py) 同梱） |
| [cleanup-branches](core/skills/cleanup-branches/SKILL.md) | `project.default_branch` 基準のマージ済み不要ブランチ安全整理（[audit_branches.py](core/skills/cleanup-branches/scripts/audit_branches.py) 同梱） |
| [audit-loop-infra](core/skills/audit-loop-infra/SKILL.md) | CLDD ループ基盤・ルール・スキル・仕様書マップの定期棚卸し・スリム化監査 |

---

## 3 階層自律開発ループ（ワークフロー＆主要ツール）

確定済み原典の作成完了後からプロジェクト完了までを、以下の 3 階層自律ループと汎用 Python ツール群（`core/tools/` → 導入先 `.cldd/tools/`）で一気通貫に駆動します。

```mermaid
flowchart TD
    CANON["確定済み原典 (spec.canon_dir)<br/>check_canon_guard.py --validate"] --> PROJ["Project Loop: run-project-loop<br/>project_tracker.py で全3桁要件IDを追跡・ロードマップ策定"]
    PROJ --> PLAN["Epic ＆ サブ Issue 自動起票<br/>(generate-detailed-issue)"]
    PLAN --> EPIC["Outer Loop: run-epic-loop<br/>epic_tracker.py + worktree_manager.py で並列・依存制御"]
    EPIC --> DEV["Inner Loop: run-dev-loop<br/>専用 worktree 実装 → verify_loop.py --full → PR作成 → 独立 review-pr 収束"]
    DEV --> MERGE["Epic 統合ブランチへ直列マージ → ベースブランチ統合 PR<br/>(full_auto 時は CI 全合格後に自動マージ＆整理)"]
    MERGE --> COLL["中間校合: collate-specs (独立コンテキスト)<br/>project_tracker.py --record-collation"]
    COLL -->|Missing / Diverged / 未カバー要件あり| PLAN
    COLL -->|全要件 verified ＆ オープン必須 Issue 0件| DONE["プロジェクト完了: 最終全量検証 ＆ レポート出力"]
```

| ツール (`core/tools/`) | 役割 |
| :--- | :--- |
| [project_tracker.py](core/tools/project_tracker.py) | 確定済み原典から全 3 桁要件 ID を抽出し、GitHub Issue/PR・校合結果（`Matched`/`Missing`/`Diverged`/`Extra`）と突合して進捗永続化・完了判定・次アクション提案を実施 |
| [epic_tracker.py](core/tools/epic_tracker.py) | Epic 配下の子 Issue 依存関係・並列スロット・統合ブランチ／統合 PR 状態を追跡 |
| [verify_loop.py](core/tools/verify_loop.py) | 内蔵コアゲート（`canon_guard` / `spec_sync` / `commit_messages`）＋ `cldd.yml` カスタムゲートの一括実行 |
| [worktree_manager.py](core/tools/worktree_manager.py) | 並列ワーカー・統合検証用の専用ワークツリー作成・一覧・削除・整理 |
| [sync_branch.py](core/tools/sync_branch.py) | ベースブランチの非破壊マージ同期とコンフリクト検知・ロールバック |
| [check_canon_guard.py](core/tools/check_canon_guard.py) | 確定済み原典の無断改変ブロックおよび要件 ID 書式・重複・逆向きリンク・階層整合検証 |
| [check_spec_sync.py](core/tools/check_spec_sync.py) | 実コード変更に対する異本仕様書同期・`spec_map.json` 実在性・相対リンク検証 |
| [check_commit_messages.py](core/tools/check_commit_messages.py) | Semantic Commit Message 規約検証 |
| [check_pr_closes.py](core/tools/check_pr_closes.py) | PR 本文の `Closes #<Issue番号>` / `No-Issue: <理由>` 規約検証 |
| [cldd_config.py](core/tools/cldd_config.py) | `cldd.yml` スキーマ検証・デフォルト解決・標準ライブラリ完結 YAML ローダー |

---

## コントリビューション・開発方針 (Contributing)

バグ報告・機能提案・ドキュメント改善の Issue や Pull Request を歓迎します。本リポジトリ自身の開発においても CLDD の共通規約に従って運用しています。

- **Issue / PR 規約**: [core/rules/cldd_issue_pr_rules.md](core/rules/cldd_issue_pr_rules.md)（5 セクション構成・ラベル運用）および [core/rules/cldd_branch_rules.md](core/rules/cldd_branch_rules.md)（`main` から `<Type>/<Issue番号>-<説明>` で作業ブランチ作成）
- **コミット規約**: [core/rules/cldd_git_rules.md](core/rules/cldd_git_rules.md)（Semantic Commit・責務ごとの分割コミット）
- **テスト・品質チェック**: PR 作成前に以下を実行し、全件合格（エラー 0・警告 0）を確認してください。

```bash
# 全単体テスト（標準ライブラリ単独環境および移植性・リンク検証を含む）
python -B -W default -m unittest discover -s tests -v

# コミットメッセージ規約チェック
python core/tools/check_commit_messages.py --base origin/main --strict
```

---

## ライセンス (License)

本プロジェクトは **[MIT License](LICENSE)** のもとで公開されています。

- 著作権表示およびライセンス全文を保持すれば、個人・商用を問わず自由に使用・複製・改変・再配布できます（無保証）。
- `init_project.py` により導入先リポジトリへコピーされる `core/` 配下（`.cldd/tools/`, `.agents/rules/cldd_*.md`, `.agents/skills/`）およびテンプレート資産にも同様に MIT License が適用されます。
- ランタイム・テストともに Python 標準ライブラリのみで完結しており、サードパーティパッケージの同梱はありません（任意利用の `PyYAML` は利用者の環境に存在する場合のみインポートされます）。
