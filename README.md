# CLDD (Collation-Driven Development / 校合駆動開発)

**CLDD（Collation-Driven Development / 校合駆動開発）** は、AI エージェントとの協働開発において **人間の認知負荷を減らしつつ仕様品質と自律開発ループの再現性を担保する** ための、技術スタック非依存・OS 非依存の開発基盤フレームワークです。

> **核心原則**: 「仕様書とソースコードの直接比較」ではなく、人間が確定する **原典（Canon / To-Be / Read-Only）** とエージェントが実コードと自動同期する **異本（Variant / As-Is）** の **校合（Collation）** によって、機能追加・不具合検出・逆輸入（Vibe-to-Canon）を駆動します。

---

## 主な特徴

- **3 層構造と権限分離**: 確定済み原典（Read-Only）を機械保護しつつ、異本（基本設計・詳細設計）を実コードの写し鏡として自動同期。
- **日英バイリンガル仕様書構成 (`cldd.yml` 駆動)**: 日本語構成（`設計/原典/`・`設計/基本設計/`・`設計/詳細設計/`）および英語構成（`docs/specs/canon/`・`docs/specs/basic_design/`・`docs/specs/detailed_design/`）を単一設定ファイル `cldd.yml` で切替可能（詳細: [docs/cldd_yml_spec.md](docs/cldd_yml_spec.md)）。
- **技術スタック・OS 非依存**: Python 3.9+ 標準ライブラリのみで動作（`PyYAML` 任意）。ビルド・テスト・Lint は `cldd.yml` の `gates.custom` へプラグイン登録可能。
- **Core / プロジェクト固有の安全な分離更新**: `init_project.py --update` と `.cldd/manifest.json` により、プロジェクト固有ファイル（`cldd.yml`, `AGENTS.md`, `.agents/rules/project_rules.md`, 仕様書群）を上書きせず Core のみ安全にアップデート可能。

---

## リポジトリ構成

```text
CLDD/
├── init_project.py             # 対象リポジトリへの導入・Core 同期 CLI
├── docs/
│   └── cldd_yml_spec.md        # cldd.yml 設定スキーマ仕様書
├── core/
│   ├── rules/                  # CLDD 共通運用ルール（全 6 ファイル → .agents/rules/）
│   ├── skills/                 # CLDD・開発ループ共通スキル（全 15 スキル → .agents/skills/）
│   ├── tools/                  # 汎用設定ローダー・検証・ループ運用ツール（→ .cldd/tools/）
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

導入時に生成・配置される主なファイル：
- **Core 管理領域（`--update` 同期対象）**: `.cldd/tools/**`, `.agents/rules/cldd_*.md`, `.agents/skills/**`, `.cldd/manifest.json`
- **プロジェクト固有領域（`--update` で上書きされない）**: `cldd.yml`, `AGENTS.md`, `.agents/rules/project_rules.md`, 仕様書スケルトン（`設計/**` または `docs/specs/**`）
- **`.gitignore` 追記**: `.agent_worktrees/`, `.agent_logs/`（既存エントリを壊さず非破壊追記）

導入後は、`cldd.yml` の `gates.custom` にプロジェクトのビルド・Lint・テストコマンドを登録し、`.agents/rules/project_rules.md` へ技術スタック固有規約を記載してください。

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
| [core/rules/cldd_loop_rules.md](core/rules/cldd_loop_rules.md) | 自律開発ループ（Inner / Outer Loop）の Verifier 保護、停止条件、専用ワークツリー、独立レビュー、Epic 運用 |
| [core/rules/cldd_branch_rules.md](core/rules/cldd_branch_rules.md) | `cldd.yml` の `project.default_branch` 基準のブランチ命名・派生元・Epic 統合ブランチ・マージフロー |
| [core/rules/cldd_git_rules.md](core/rules/cldd_git_rules.md) | Semantic Commit 規約、分割コミット粒度、`.gitignore` 保護、コミット前チェック |
| [core/rules/cldd_issue_pr_rules.md](core/rules/cldd_issue_pr_rules.md) | Issue 5 セクション必須構成、ラベル運用、GitHub Sub-issues 紐づけ、PR 規約、レビュー重要度 4 段階、`gh` UTF-8 規約 |
| [core/rules/cldd_ui_spec_rules.md](core/rules/cldd_ui_spec_rules.md) | UI を持つプロジェクト向け（任意適用）の画面設計 UI 仕様書・デザイントークン・状態表現・Mermaid 規約 |

---

## 共通スキル一覧（`core/skills/`・全 15 スキル）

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

### GitHub Issue / PR・自律開発ループ系（9 スキル）

| スキル | 説明 |
| :--- | :--- |
| [generate-detailed-issue](core/skills/generate-detailed-issue/SKILL.md) | 事前調査・5 セクション構成・ラベル確認・GitHub Sub-issues 紐づけを含む Issue 作成・更新 |
| [create-pr-from-issue](core/skills/create-pr-from-issue/SKILL.md) | Issue 把握・実装・`verify_loop.py --full` 検証・分割コミット・セルフレビュー・PR 作成 |
| [review-pr](core/skills/review-pr/SKILL.md) | 独立コンテキストによる GitHub PR レビュー・セルフレビュー・インラインコメント投稿 |
| [address-pr-review](core/skills/address-pr-review/SKILL.md) | PR 指摘取得・妥当性判定・修正・検証・分割 Push・各コメント個別返信 |
| [run-dev-loop](core/skills/run-dev-loop/SKILL.md) | 単一 Issue 向け自律開発ループ（Inner Loop：実装〜独立レビュー収束〜振り返り） |
| [run-epic-loop](core/skills/run-epic-loop/SKILL.md) | Epic 配下の複数子 Issue を依存・並列制御して完遂する外側ループ（Outer Loop） |
| [close-completed-issues](core/skills/close-completed-issues/SKILL.md) | オープン Issue 監査・完了済み通常 Issue クローズ・Epic 進捗最新化（[audit_open_issues.py](core/skills/close-completed-issues/scripts/audit_open_issues.py) 同梱） |
| [cleanup-branches](core/skills/cleanup-branches/SKILL.md) | `project.default_branch` 基準のマージ済み不要ブランチ安全整理（[audit_branches.py](core/skills/cleanup-branches/scripts/audit_branches.py) 同梱） |
| [audit-loop-infra](core/skills/audit-loop-infra/SKILL.md) | CLDD ループ基盤・ルール・スキル・仕様書マップの定期棚卸し・スリム化監査 |

---

## テストの実行

```bash
python -m unittest discover -s tests -v
```
