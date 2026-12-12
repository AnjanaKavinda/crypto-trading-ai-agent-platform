# Domain Contract Registry

Registry approval defines cross-domain semantics and ownership only. It does not approve implementation schemas, technology providers, or runtime integrations.

## Classification policy

Only genuine cross-domain contracts receive `C-###`.

| Class | `C-###` eligible | Rule |
|---|---|---|
| Cross-domain contract | Yes | Shared semantic interface crossing bounded domains, with one authoritative producer, primary consumers, and a safety-relevant invariant. |
| Embedded/value object | No | Structured field inside a canonical contract; semantics scoped by parent contract. |
| Enum / state vocabulary | No | Allowed states, lifecycle values, or policy enums used by contracts. |
| Internal service record | No | Service-local implementation record, report, or adapter detail; may be surfaced via read models but not as canonical cross-domain meaning. |
| UI / read-model DTO | No | Frontend/view projection; cannot redefine domain semantics. |
| Architecture/development-governance artifact | No | Repository/process/governance artifact (ADR, CI, release, roadmap, traceability). |

## Canonical cross-domain contracts

IDs `C-001`–`C-060` are preserved unchanged. New IDs are appended sequentially.

| ID | Contract | Owner/Producer | Primary Consumers | Core invariant |
|---|---|---|---|---|
| C-001 | MarketData | Data | Analysis, Research | Normalized market observations; not analysis. |
| C-002 | MarketSnapshot | Data | Analysis, Strategy, Learning | Point-in-time market state with source references. |
| C-003 | DataQualityReport | Data Quality | All downstream domains | Versioned quality assessment; v1 preserves scalar scores, while v2 makes per-dimension availability, measurement basis, policy, and evidence explicit. |
| C-004 | FeatureSet | Feature/Quant | Analysis, Validation | Versioned deterministic derived features. |
| C-005 | MarketRegime | Regime Engine | Analysis, Strategy, Validation, Risk, UX, Learning | Contextual regime classification with evidence and validity window. |
| C-006 | MarketContext | Analysis | Strategy | Chat 5 analytical synthesis; cannot authorize trades. |
| C-007 | AnalysisSnapshot | Analysis | Strategy, Audit, Learning | Immutable/versioned analytical output snapshot. |
| C-008 | EvidenceItem | Analysis/Data | Strategy, Validation, UX, Audit | Traceable evidence with source, time, method, reliability and expiry. |
| C-009 | ConfluenceAssessment | Meta Analysis | Strategy | Evidence-backed categorical support/neutral/contradiction with explicit dependence; never raw vote counting. |
| C-010 | ConflictAssessment | Meta Analysis | Strategy, Safety | Conflicting evidence and severity. |
| C-011 | FundamentalAssessment | Fundamental | MarketContext | Crypto-native fundamental evidence. |
| C-012 | TechnicalAssessment | Technical | MarketContext | Deterministic/structured technical findings. |
| C-013 | SMCAssessment | SMC | MarketContext | Structured SMC observations and invalidation. |
| C-014 | WyckoffAssessment | Wyckoff | MarketContext | Structured phase/event interpretation. |
| C-015 | DerivativesAssessment | Derivatives | MarketContext | Funding, OI, liquidation, basis and positioning evidence. |
| C-016 | OnChainAssessment | On-chain | MarketContext | Blockchain-native activity/flow evidence. |
| C-017 | SentimentAssessment | Sentiment | MarketContext | Sentiment/narrative evidence with provenance. |
| C-018 | EventRiskAssessment | Event Risk | Strategy, Risk, Safety, UX | Known event risks and timing windows. |
| C-019 | AdversarialAssessment | Critic | Strategy, Meta Analysis | Counter-thesis, failure conditions and contradictory evidence. |
| C-020 | Strategy | Strategy | Strategy Engine, Research | Immutable strategy identity and rules family. |
| C-021 | StrategyVersion | Strategy Governance | Validation, Signal, Learning | Schema 1 remains frozen; schema 2 adds typed same-version condition/group invalidation rules. Versioned rules/parameters/eligibility with lifecycle status. |
| C-022 | StrategyEligibility | Strategy | Signal | Eligibility by asset/timeframe/regime/data state. |
| C-023 | SignalCandidate | Signal | Qualification | Candidate setup; never an order. |
| C-024 | SignalEvidencePackage | Signal | Validation, Risk, Approval, UX | v1 retained; v2 is pre-qualification evidence ending at the exact C-023 candidate. |
| C-025 | SignalQualification | Signal/Validation | Risk, UX | v1/v2 retained; ADR-0030 adds the C-028v3-bound schema-3 structural consumer; verified issuance/runtime integration remain pending. |
| C-026 | NoTradeDecision | Signal | UX, Risk, Safety, Learning | Schema 1 reason vocabulary is frozen; schema 2 adds only typed `INVALID_PROVENANCE` while preserving first-class abstention semantics. |
| C-027 | BacktestResult | Quant Validation | Validation, Research | v1 retained; v2 cost-assumption value objects express APPLICABLE / NOT_APPLICABLE / UNKNOWN explicitly; ADR-0019 v3 binds exact dataset/manifest, typed costs and simulation provenance. |
| C-028 | ValidationResult | Quant Validation | Risk, Approval | v1 retained; v2 binds qualification rules and authoritative results. ADR-0030 adds the schema-3 structural result/codec; verified issuance and consumer integration remain pending. |
| C-029 | WalkForwardResult | Quant Validation | Validation, Learning | V1 remains unchanged. ADR-0023 adds observation-only Spot schema 2 binding planned folds, exact C-071v2/C-027v3/#94 evidence, journal receipts, explicit unavailable states, and descriptive aggregates; no qualification or retention authority. |
| C-030 | RobustnessResult | Quant Validation | Risk, Governance | Sensitivity/Monte Carlo/regime robustness summary. |
| C-031 | CalibrationResult | Quant/Model Evaluation | Meta Analysis, Learning | Calibration separate from AI confidence. |
| C-032 | AccountSnapshot | Risk | Risk, Approval, Execution | Point-in-time account state. |
| C-033 | PortfolioSnapshot | Risk | Risk, Approval | Point-in-time portfolio exposures/correlations. |
| C-034 | RiskProposal | Risk | Approval | Schema 1 unchanged. Issue #113 adds offline deterministic assembly and an immutable source/output replay snapshot; no approval or execution authority. |
| C-035 | RiskAssessment | Risk | Approval, Audit | Detailed deterministic risk checks and vetoes. |
| C-036 | PositionSizingResult | Risk | RiskProposal | Deterministic sizing result. |
| C-037 | ApprovalRequest | Approval Gateway | Human/UX | Exact configuration presented for decision. |
| C-038 | ApprovalDecision | Human Gateway | Execution | Authenticated decision bound to exact configuration. |
| C-039 | ExecutionIntent | Execution Gateway | Execution Engine | Approved, risk-valid, idempotent intent. |
| C-040 | Order | Execution | Exchange, Monitoring, Audit | Order state and exchange identifiers. |
| C-041 | Fill | Execution/Exchange | Position, Reconciliation | Fill execution fact. |
| C-042 | Position | Portfolio/Execution | Monitoring, Risk, UX | Authoritative position state. |
| C-043 | Trade | Trade Lifecycle | Learning, Audit | Lifecycle aggregate of approved execution. |
| C-044 | TradeOutcome | Trade Lifecycle | Learning, Performance | Actual outcome distinct from counterfactuals. |
| C-045 | Experience | Learning | Evaluation, Memory | Immutable decision lifecycle reference. |
| C-046 | LearningObservation | Learning | Insight | Observed pattern with support and scope. |
| C-047 | LearningInsight | Learning | Hypothesis | Evidence-bounded insight; not production authority. |
| C-048 | Hypothesis | Research/Learning | Experiment | Falsifiable proposed improvement. |
| C-049 | Experiment | Research | Quant Validation | Versioned controlled test. |
| C-050 | ExperimentResult | Quant/Learning | Governance | Validated/inconclusive/degraded comparison. |
| C-051 | StrategyChangeProposal | Learning/Governance | Governance | Proposal only; cannot directly mutate production. |
| C-052 | AgentPerformance | Evaluation | Orchestrator, Governance, UX | Contextual reliability/calibration/drift. |
| C-053 | StrategyPerformance | Evaluation | Governance, UX | Performance by version/regime/asset/timeframe. |
| C-054 | SystemAwarenessSnapshot | Awareness | Orchestrator, UX, Safety | Data/agent/strategy/risk/execution/unknown state. |
| C-055 | DriftAssessment | Evaluation | Governance, Safety | Data/model/prompt/strategy/calibration drift. |
| C-056 | KnowledgeArtifact | Knowledge Governance | Retrieval, Research | State-labelled knowledge with provenance. |
| C-057 | GovernanceDecision | Governance | Deployment, Registry | Approved/rejected/shadow/paper/rollback decision. |
| C-058 | SafetyDecision | Safety Control Plane | All control/execution paths | Fail-closed safety policy decision. |
| C-059 | TradingReadinessState | Safety | Approval, Execution, UX | READY/DEGRADED/BLOCKED/EMERGENCY/UNKNOWN. |
| C-060 | AuditEvent | Audit | Audit Store, Security | Immutable material action/decision event. |
| C-061 | AgentDefinition | Agent Governance | Orchestrator, Evaluation, Safety | Declares bounded role, allowed inputs/outputs, and non-escalatable authority. |
| C-062 | AgentResult | Agent Runtime | Orchestrator, Handoff, Audit | Structured, attributable, time-bounded output for a specific task context. |
| C-063 | AgentPermissionProfile | Security Governance | Orchestrator, Safety, Approval | Machine-enforceable least-privilege runtime grant bound to role/mode and constrained by `AgentPermissionPolicy`. |
| C-064 | AgentToolAccess | Orchestrator Security | Runtime Agent Shell, Audit | Tool grant is explicit, scoped, revocable, and never implies execution authority. |
| C-065 | AgentHandoff | Orchestrator | Downstream Agents, Audit, Learning | Handoff preserves provenance, unresolved risks, and bounded responsibilities. |
| C-066 | AgentEvaluation | Evaluation | Governance, Learning, Orchestrator | Evaluation is evidence-based and cannot directly modify production execution/risk behavior. Schema 1 is one evaluation per C-062 result; see the Version Registry for the bounded PERSONAL_SPOT_RESEARCH implementation. |
| C-067 | ModelRoutingDecision | Model Governance | Runtime Agent Router, Audit, Safety | Model/provider choice must be explicit, attributable, and policy-compliant. |
| C-068 | FibonacciAssessment | Technical Analysis | MarketContext, Strategy | Fibonacci findings are reproducible from deterministic inputs and include invalidation context. |
| C-069 | AnalyticalUncertainty | Analysis | Strategy, UX, Safety | Uncertainty must be explicit and cannot be converted into trade authority. |
| C-070 | Signal | Signal Engine | Risk, Approval, UX | Schemas 1/2 remain frozen. ADR-0030 adds schema-3 structural lineage and exact context/regime binding; no verified issuer/runtime integration or execution authority is enabled. Never a substitute for `ExecutionIntent`. |
| C-071 | OOSResult | Quant Validation | ValidationResult, Governance, Risk | Out-of-sample evidence is explicitly partitioned from in-sample optimization. ADR-0022 adds observation-only schema 2 for exact Spot C-027v3/dataset/metrics/protocol/journal closure and zero/inconclusive samples; v1 unchanged. No schema-2 qualification or retained storage approval. |
| C-072 | MonteCarloResult | Quant Validation | RobustnessResult, Risk, Governance | V1 remains unchanged. ADR-0024 adds observation-only Spot schema 2 binding exact C-027v3/#94 provenance and deterministic block-bootstrap assumptions, units, seed, source-return digest, and terminal state; no C-030/qualification integration or retention. |
| C-073 | SensitivityResult | Quant Validation | RobustnessResult, Risk | V1 remains unchanged. ADR-0025 adds observation-only Spot schema 2 bound to exact C-027v3/#94 scenarios, policy, parameter/cost assumptions, metrics, and provenance; no qualification integration or retention. |
| C-074 | RegimeValidationResult | Quant Validation | ValidationResult, Strategy, Risk | V1 regime-scope semantics remain unchanged. ADR-0026 adds observation-only Spot schema 2 binding exact C-027v3/#94 runs to decision-time C-005 contexts and explicit asset/timeframe coverage; no C-030/C-028 qualification or retention authority. |
| C-075 | PositionSnapshot | Portfolio | Risk, Reconciliation, UX | Point-in-time position truth is attributable and reconcilable to fills/orders. |
| C-076 | LeverageAssessment | Risk | RiskProposal, Approval | Schema 1 remains unchanged. Offline leverage/margin assessment is deterministic, fail-closed on unknown evidence, and never grants overall risk acceptance, approval, or execution authority. |
| C-077 | LiquidationAssessment | Risk | RiskProposal, Approval, Safety | Schema 1 and its constructor/consumers remain unchanged. Issue #110 adds a pure offline assessment of caller-supplied, versioned LINEAR liquidation-price evidence; it never calculates or authenticates an exchange liquidation price. |
| C-078 | StopLossAssessment | Risk | RiskProposal, Approval | Stop-loss validity must align with strategy logic and maximum-loss policy bounds. |
| C-079 | TakeProfitAssessment | Risk | RiskProposal, Approval | Take-profit targets must preserve risk-reward and invalidation consistency. |
| C-080 | PortfolioImpact | Risk Engine | Approval, Safety, UX | Schema 1 remains unchanged. Issue #111 adds bounded offline before/after exposure, concentration, liquidity, margin and total-risk checks; a single-trade pass cannot bypass a portfolio veto. |
| C-081 | StressTestResult | Risk Engine | Risk, Governance, Safety | Schema 1 remains unchanged. Issue #112 assesses supplied offline stress projections and finite net-PnL paths; conditional ruin frequency is a typed helper observation, not a calibrated probability or C-072 Risk consumer. |
| C-082 | RiskDecision | Risk | Approval, Execution, Audit | Deterministic risk verdict is authoritative for risk gating and cannot independently authorize execution outside approved/revalidated `ExecutionIntent` flow. |
| C-083 | RiskRevalidationResult | Risk | Approval, Execution, Safety | Schema 1 unchanged. GitHub #114 adds offline material-change/expiry detection, full risk rebuild and immutable supersession; approval/readiness workflow integration remains downstream. |
| C-084 | OrderRequest | Execution Gateway | Exchange Adapter, Audit | Exchange submission request must derive from approved intent and enforce idempotency binding. |
| C-085 | ExchangeOrder | Exchange Adapter | Execution, Reconciliation, Monitoring | Exchange-specific order state must reconcile back to canonical `Order` without semantic drift. |
| C-086 | SecurityEvent | Security | Safety, Audit, Governance | Security-critical event triggers governed response paths; no silent suppression. |
| C-087 | FailureEvent | Runtime Services | Safety, Recovery, Audit | Critical failure events are explicit, attributable, and policy-routable. |
| C-088 | RecoveryAction | Recovery Control Plane | Runtime Services, Audit, Governance | Recovery actions are policy-bounded, idempotent where required, and never bypass safety gates. |
| C-089 | PromptInjectionAssessment | Security | Safety, Agent Governance, Audit | Prompt-injection risk is explicit and must gate unsafe tool/authority escalation. |
| C-090 | CounterfactualAnalysis | Evaluation | Governance, Strategy Evaluation | Counterfactual outcomes remain distinct from factual trade outcomes and audit history. |
| C-091 | DataSourceRecord | Data | Analysis, Validation, Audit | Immutable source/provider/time/licensing/provenance identity for ingested data. |
| C-092 | DatasetVersion | Data Governance | Validation, Research, Audit | Exact reproducible dataset composition and lineage; never silently mutated. |
| C-093 | AgentIndependenceReport | Evaluation | Meta Analysis, Governance, Audit | Records exact evidence/source/binding/method overlap; unknown remains unknown and no statistical independence or correlation is inferred. |
| C-094 | BiasCheckReport | Quant Validation | Validation, Governance, Audit | Schema 1 remains unchanged. ADR-0027 adds observation-only Spot schema 2 binding exact archive-backed C-027v3 replay/request/trace, C-021, and C-092/C-101/C-102/C-103/C-091 provenance. Only point-in-time/look-ahead checks can be supported by verified replay; seven other categories remain explicitly inconclusive. No qualification or retention authority. |
| C-095 | ExecutionReport | Execution | Reconciliation, Monitoring, Audit, Safety | Attributable execution outcome including partial/unknown/failure states; never treated as reconciled by assumption. |
| C-096 | ReconciliationReport | Reconciliation | Portfolio, Risk, Safety, Audit | Internal-versus-exchange deltas remain explicit and block conflicting action while unresolved. |
| C-097 | SafetyPolicy | Safety Governance | Safety Control Plane, Approval, Execution, Audit | Versioned fail-closed policy authority that control decisions must enforce. |
| C-098 | AgentPermissionPolicy | Security Governance | Orchestrator, Safety, Audit | Versioned least-privilege authority ceiling that runtime profiles cannot exceed. |
| C-099 | SafetyIncidentReport | Security | Safety, Operations, Governance, Audit | Immutable incident scope/evidence/response status with no silent suppression. |
| C-100 | ChampionChallengerRecord | Evaluation | Validation, Governance, Registry, Audit | Versioned champion/challenger comparison record; cannot authorize automatic production promotion. |
| C-101 | HistoricalUniverse | Data | Research, Validation | Complete, source-bound, versioned membership with separate effective and knowledge intervals; retain delisted instruments historically. |
| C-102 | ObservationRevision | Data | Research, Validation | Immutable observation identity and explicit supersession ancestry; later availability cannot leak into earlier cutoffs. |
| C-103 | ReconstructionManifest | Data | Research, Validation, Audit | Pins universe, selected revisions, ancestry/source hashes, dataset version and deterministic selection policy. |
| C-104 | OrderFlowAssessment | Analysis | MarketContext, Strategy, Audit, Learning | Per-metric order-flow availability and evidence are bound to exact modality inputs; assessment cannot authorize trades. |
| C-105 | MultipleTestingAssessment | Quant Validation | Research, Audit | Schema 1 records only exact supplied C-071v2 protocol/journal attempts with unadjusted descriptive status; no correction, holdout selection, qualification, learning, or retention authority. |
| C-106 | ValidationFreshnessAssessmentV1 | Quant Validation | Research, Governance, Audit | Schema 1 observes freshness for the exact supplied C-028v2/C-024v2 pair and explicit typed current snapshot; it preserves validation outcome and grants no qualification, approval, activation, readiness, or retention authority. |

Issue #45 additive extension: owner approval on 2026-09-28. C-101–C-103 start
at schema `1`; C-001–C-100 retain their existing layouts and IDs.
`HistoricalEvidencePin` is an embedded value object. `HistoricalReconstruction`
is an internal result, not an additional canonical contract. Universe/source
completeness must originate in trusted ingestion; these contracts cannot prove
external provider truth or that a caller omitted no history. C-101 is pinned
explicitly, never selected from today's watchlist. C-102 keys include provider,
venue, instrument, kind, stable observation key and event time. The only initial
ordering policy is `explicit-supersedes-v1`; no guessed numeric/lexical ordering.

## C-003 schema evolution

C-003 schema `1` remains the existing `DataQualityReport` contract without
payload or identity changes. Schema `2` is a separate representation with one
typed result for each quality dimension, explicit measured/not-applicable/
unavailable state, versioned assessment policy, and auditable measurement or
evidence basis. Both use `wire-1`; the C-003 schema version selects the model.
Schema `2` has lineage identity version `2`, while historical schema `1`
records retain identity version `1` and their original digests.

Schema `2` was initially decode/read compatibility only. No general producer
or analysis consumer is enabled by that compatibility boundary. A producer
must resolve and validate the exact assessment-policy definition before
producing a v2 report; unknown policy versions fail closed.

Issue #375 adds the approved single-source Spot OHLCV C-003 schema-2 assessment
as an in-memory report for the C-005 Spot regime path. It reuses the existing
`personal-binance-spot-ohlcv-v1` thresholds and v1 deterministic score
calculation, resolves timeframe/window/cutoff through the C-003 v2 policy
registry, and binds every measured dimension to the canonical C-002 snapshot
digest. C-003 schema-1 storage and response projection remain unchanged; v2
general lineage writes and persistence remain disabled. The C-005 regime
evidence identifies the actual C-003 schema-2 report and policy. The policy
does not assert independent-source comparison or provider truth. The later
owner-approved ADR-0012 exception permits only the exact C-003 v2 closure for
the personal local Spot analysis lineage path; see its issue-specific entry in
the version registry. This does not enable other C-003 v2 producers or writers.

## Issue #341 — versioned order-flow analysis contracts

The repository owner approved Option 2 in merged PR #340 for issue #338. C-104
is allocated additively as the next sequential ID, with schema `1`;
C-006/C-007/C-008 schema `1` identities and bytes remain unchanged. Their
schema-2 forms use the existing `canonical-json-v1` / `wire-1` encoding and
explicit schema dispatch. C-007 schema 2 is the immutable modality input
manifest; C-008 schema 2 binds evidence to the manifest bindings actually used;
C-006 schema 2 references that manifest and typed assessments without copying
its binding list. C-003 v2 remains in-memory only: this allocation does not
enable report writes, persistence, or a producer.

C-104 `OrderFlowAssessment` is analysis-only. Its schema-1 metric vocabulary
separately represents best bid/ask, midpoint, absolute spread, spread bps,
bid/ask depth and notional, book imbalance, trade-record count, buy/sell
aggressor volume, volume delta, and cumulative delta. Each component has an
explicit `AVAILABLE`, `PARTIAL`, or `UNAVAILABLE` state, a typed value and unit,
and binds to exactly one modality: book components to one point-book binding,
trade components to one exact trade-window binding. Trade-record count is a
non-negative integer with unit `trades`; spread bps uses unit `bps`; book
imbalance uses `ratio`. Price and notional components use the assessment's
explicit quote unit; depth and trade-volume/delta components use its explicit
base unit. Validation requires those base/quote units to match the exact
resolved C-003 modality policy. The assessment grants no signal, risk, approval,
or execution authority.

## Issue #101 — C-105 multiple-testing observation

C-105 schema 1 is an observation-only PERSONAL_SPOT_RESEARCH record over one
exact supplied `OOSResearchJournal`/`OOSProtocolV2` chain and its issued
C-071v2 result. Its plan is frozen before protocol-scoped access or trials. It
preserves exact protocol events and existing C-027v3/#94 evidence references
without applying a correction or ranking/selecting holdout outcomes. The
correction state is `NOT_APPLIED` and the interpretation is
`UNADJUSTED_DESCRIPTIVE_ONLY`. It neither proves global history completeness nor
grants qualification, learning, retention, risk, approval, or execution
authority. See [ADR-0028](../adr/ADR-0028-spot-multiple-testing-observation-boundary.md).

## Issue #102 — C-106 validation freshness observation

C-106 schema 1 is an on-demand, immutable PERSONAL_SPOT_RESEARCH assessment of
one exact supplied C-028v2 result and its exact C-024v2 evidence package against
an explicit typed current snapshot and timezone-aware `as_of`. It compares
artifact identity, schema, and content digest; missing/uncomparable current
evidence is `INCONCLUSIVE`, explicit changes are `STALE`, and declared expiry is
`EXPIRED` at the boundary. The original C-028 outcome and gate evidence remain
unchanged. A missing original code-build identity is inconclusive; no method or
runtime identity substitutes for it. C-106 never resolves latest/global state,
calculates rolling decay metrics, changes qualification, or grants production
eligibility, approval, activation, readiness, or retention. See
[ADR-0029](../adr/ADR-0029-validation-freshness-assessment-boundary.md).

## Issue #370 — Additive analysis contract schemas

C-009 and C-010 schema 1 retain their existing numeric fields and exact
serialization. Their schema-2 forms use independent categorical vocabularies:
C-009 evidence strength is `VERY_STRONG`, `STRONG`, `MODERATE`, `WEAK`, or
`UNKNOWN`, while evidence dependence is a required separate field; C-010
severity is `LOW`, `MODERATE`, `HIGH`, `CRITICAL`, or `UNKNOWN`. No conversion
between schema-1 numbers and schema-2 categories is defined.

C-006 schema 3 carries only the C-009/C-010 schema-2 forms and binds to a
C-007 schema-3 manifest. C-007 schema 3 adds canonical output references that
bind C-009/C-010/C-093 contract IDs, identities, schema/lineage versions, and
content digests. The schema-3 implementation adds no producer or calculation
authority. C-093's report implementation remains owned by issue #67.

Issue #374 adds an additive Spot OHLCV path: C-007 schema 4 explicitly binds
`spot-ohlcv` inputs and their exact C-002/C-003/C-001/C-091 records, timeframe,
window, C-005 schema-1/lineage-1 regime, and C-008 schema-2/lineage-2 evidence.
The existing C-008 schema-2 fields are reused only through the C-007 v4
binding-aware validator; no C-008 wire field or historical payload is changed.
C-009/C-010 schema 3 retain the #370 categorical states and bind to C-007
schema 4. C-006 schema 4 contains those new output types and an exact C-007 v4
reference. C-093 remains owned by #67; its exact schema/lineage, method, and
digest must resolve through that owner's registry before validation. This
path grants no calculation, qualification, risk, approval, or execution
authority.

Issue #67 registers the first C-093 owner version as schema/lineage `1/1`
through `C093Registry`. The canonical immutable report binds the exact C-002
snapshot, C-007 v4 manifest ID/schema, C-005 regime, C-003 quality report,
canonical C-007 Spot binding digest, C-008 evidence, participant methods, and
analysis window. The report deliberately does not include the final C-007
manifest digest because that manifest commits to this report's output
reference. Pairwise
factors record observed shared evidence, sources, bindings, windows, methods,
agents, models, and prompts. Shared inputs are marked `PARTIALLY_DEPENDENT`;
absence of observed overlap is `UNKNOWN`. The report never claims statistical
independence or estimates statistical correlation. C-093 references resolve
only when the complete identity, owner-registered versions/method, and
canonical digest match.

The Spot C-009/C-010 schema-3 calculators consume the resolver-validated C-005
regime and exact READY findings. C-009 combines the regime direction with
typed finding directions and preserves categorical component strengths, but
returns `INDETERMINATE` with aggregate strength `UNKNOWN`: C-007 v4 has one
OHLCV input and cannot establish the meaningfully independent streams that
Chat 5 requires for a valid confluence. Analytical confidence remains
unavailable (`NOT_ASSESSED`). It does not weight or count correlated features.
C-010 emits records only for
opposing directions; unresolved materiality remains `UNKNOWN`, and critical
severity requires an explicitly invalid premise or unsafe-to-rely finding.
Both calculators preserve exact evidence, method, snapshot, quality, and
expiry references and grant no strategy, risk, approval, or execution
authority. This is the bounded Spot analysis slice; full Chat 5 and held
issues #39–#43 remain open/on hold.

## Canonical name / alias / supersession clarifications

| Canonical | Alias / related name | Disposition |
|---|---|---|
| C-045 Experience | ExperienceRecord | Alias for canonical cross-domain meaning in Chat 13 usage. |
| C-070 Signal | SignalCandidate (C-023), SignalQualification (C-025), NoTradeDecision (C-026) | Distinct lifecycle contracts: candidate → qualification/NO_TRADE → qualified signal. C-070v2 binds exact versioned lineage. `Signal` cannot bypass qualification. |
| C-024 SignalEvidencePackage | EvidenceGraph | `EvidenceGraph` is an embedded/value-object structure within the package, not a separate canonical contract. |
| C-063 AgentPermissionProfile | AgentPermissionPolicy (C-098) | `AgentPermissionPolicy` is the canonical versioned authority ceiling; `AgentPermissionProfile` is a runtime grant constrained by that ceiling. Neither grants trade approval or exchange execution authority. |
| C-031 CalibrationResult | CalibrationRecord | Alias in Chat 13 terminology. |

## Chats 2–13 coverage and disposition

Every explicit required name is dispositioned as registered canonical contract, alias, value object, enum/state vocabulary, internal service record, UI/read-model DTO, or governance artifact.

| Chat | Required names | Disposition |
|---|---|---|
| Chat 2 | SystemContext, ArchitectureDecisionRecord, PlaneBoundary, ServiceBoundary, EventBoundary, DeploymentBoundary, IntegrationBoundary, RuntimeMode, EnvironmentBoundary | Governance artifacts except `RuntimeMode` (enum/state vocabulary). |
| Chat 3 | AgentDefinition, AgentResult, AgentPermissionProfile, AgentToolAccess, AgentHandoff, AgentEvaluation, AdversarialAssessment, AgentIndependenceReport, ModelRoutingDecision | Registered: C-061, C-062, C-063, C-064, C-065, C-066, C-019, C-093, C-067. |
| Chat 4 | MarketData, MarketSnapshot, DataQualityReport, DataSourceRecord, DatasetVersion, EventData, FundamentalData, OnChainData, DerivativesData, SentimentData, MacroData, FeatureSet | Registered: C-001, C-002, C-003, C-091, C-092, C-004. Data-type payloads (`EventData`, `FundamentalData`, `OnChainData`, `DerivativesData`, `SentimentData`, `MacroData`) are embedded/value objects. |
| Chat 5 | MarketContext, AnalysisSnapshot, EvidenceItem, TechnicalAssessment, FundamentalAssessment, SMCAssessment, WyckoffAssessment, FibonacciAssessment, DerivativesAssessment, OnChainAssessment, SentimentAssessment, EventRiskAssessment, MarketRegime, ConfluenceAssessment, ConflictAssessment, AdversarialAssessment, AnalyticalUncertainty | Registered: C-006, C-007, C-008, C-012, C-011, C-013, C-014, C-068, C-015, C-016, C-017, C-018, C-005, C-009, C-010, C-019, C-069. |
| Chat 6 | Strategy, StrategyVersion, StrategyEligibility, StrategyCondition, SignalCandidate, Signal, SignalEvidencePackage, EvidenceGraph, SignalQualification, QualificationRuleSet, NoTradeDecision, NoTradeReason, SignalLifecycleState | Registered: C-020, C-021, C-022, C-023, C-070, C-024, C-025, C-026. C-021v2 includes `InvalidationRuleSetV2`/`InvalidationTriggerV2`; C-070v2 includes exact `SignalLineageV2`. `StrategyCondition`, `QualificationRuleSet`, `NoTradeReason` are embedded/value objects. `EvidenceGraph` embedded/value object alias under C-024. `SignalLifecycleState` enum/state vocabulary. |
| Chat 7 | BacktestResult, ValidationResult, OOSResult, WalkForwardResult, RobustnessResult, BiasCheckReport, MultipleTestingObservation, MonteCarloResult, SensitivityResult, RegimeValidationResult, ValidationFreshness, DatasetVersion, StrategyValidationStatus | Registered: C-027, C-028, C-071, C-029, C-030, C-094, C-105, C-072, C-073, C-074, C-092, C-106. `ValidationFreshness`, `StrategyValidationStatus` enum/state vocabularies. C-105 and C-106 implement bounded observation-only exceptions in ADR-0028 and ADR-0029; neither grants downstream authority. |
| Chat 8 | AccountSnapshot, PortfolioSnapshot, PositionSnapshot, RiskProposal, RiskAssessment, PositionSizingResult, LeverageAssessment, LiquidationAssessment, StopLossAssessment, TakeProfitAssessment, PortfolioImpact, StressTestResult, RiskDecision, RiskRevalidationResult | Registered: C-032, C-033, C-075, C-034, C-035, C-036, C-076, C-077, C-078, C-079, C-080, C-081, C-082, C-083. |
| Chat 9 | ApprovalRequest, ApprovalDecision, ApprovalBindingHash, ExecutionIntent, OrderRequest, Order, ExchangeOrder, Fill, Position, Trade, ExecutionReport, ReconciliationReport, IdempotencyKey, ExecutionState | Registered: C-037, C-038, C-039, C-084, C-040, C-085, C-041, C-042, C-043, C-095, C-096. `ApprovalBindingHash`, `IdempotencyKey` embedded/value objects. `ExecutionState` enum/state vocabulary. |
| Chat 10 | SafetyPolicy, SafetyDecision, TradingReadinessState, KillSwitchState, CircuitBreakerState, SecurityEvent, AuditEvent, FailureEvent, RecoveryAction, AgentPermissionPolicy, PromptInjectionAssessment, SafetyIncidentReport | Registered: C-097, C-058, C-059, C-086, C-060, C-087, C-088, C-098, C-089, C-099. `KillSwitchState`, `CircuitBreakerState` enum/state vocabularies. |
| Chat 11 | SignalViewModel, EvidenceReportView, RiskProposalView, ApprovalView, NoTradeView, AgentHealthView, SystemAwarenessView, StrategyPerformanceView, AuditTimelineView, ExecutionMonitorView, GovernanceQueueView | All classified as UI/read-model DTOs (presentation contracts only; no `C-###`). |
| Chat 12 | MethodologyCategory, IndicatorMetadata, FundamentalAssessment, TechnicalIndicatorAssessment, OnChainAssessment, SentimentAssessment, ConfluenceIndependenceAssessment, TraderFacingExplanation, RepositoryMap, ImplementationSlice, CopilotTaskPrompt, DefinitionOfDone, TestTraceabilityMatrix, ContractRegistry, ADR, MigrationPlan, ReleaseGate, EnvironmentConfig, CIValidationReport, agent matrix, handoff matrix, evidence graph, decision provenance, permission matrix, state machines, version registry, audit matrix, failure matrix, test traceability matrix | Registered: C-011, C-012, C-016, C-017. `TechnicalIndicatorAssessment` aliases Technical scope under C-012. `ConfluenceIndependenceAssessment` aliases independence logic across C-009 and C-093. `MethodologyCategory` enum/state vocabulary. `IndicatorMetadata`, `EnvironmentConfig` embedded/value objects. `TraderFacingExplanation` UI/read-model DTO. Remaining names are governance artifacts. |
| Chat 13 | ExperienceRecord, LearningObservation, LearningInsight, Hypothesis, Experiment, ExperimentResult, CounterfactualAnalysis, AgentPerformance, StrategyPerformance, CalibrationRecord, DriftAssessment, SystemAwarenessSnapshot, KnowledgeArtifact, GovernanceDecision, StrategyChangeProposal, ChampionChallengerRecord | Registered: C-045 (alias `ExperienceRecord`), C-046, C-047, C-048, C-049, C-050, C-090, C-052, C-053, C-031 (alias `CalibrationRecord`), C-055, C-054, C-056, C-057, C-051, C-100. |

## Issue #103 — embedded risk policy/configuration values

`RiskLimitScope`, `RiskLimitDefinition`, and `RiskLimitPolicyConfiguration` are
immutable embedded/value objects under the existing Chat 8 risk contracts; they
are not new cross-domain contracts and receive no `C-###` identifier. Their
scope precedence is `SYSTEM > ACCOUNT > PORTFOLIO > STRATEGY > TRADE >
USER_REQUEST`. A supplied applicable lower-level definition cannot disable,
soften, replace with a non-comparable limit, or weaken a `HARD` parent; only an
equal or tighter comparable `HARD` bound is permitted. Omitted external policy
definitions cannot be detected, so these objects do not prove policy
completeness. Existing `PASS_WITH_WARNING` behavior is preserved; these values
do not enforce downstream human review or acknowledgment for soft breaches.

This is a typed value-object and validation boundary only. It adds no default
policy or thresholds, policy store/resolver/API/database/migration, risk
consumer, account/portfolio calculation, approval, or execution authority.

## Issue #104 (canonical 102) — offline account evidence

The frozen `OFFLINE_ACCOUNT_EVIDENCE` scope adds only nonpersisted, immutable
`AccountEvidenceContext`, `AccountPermissionObservations`,
`OfflineAccountEvidence`, and `OfflineAccountAssessment` values in the risk
package. These are embedded/internal values, not new `C-###` contracts.
`AccountSnapshot` C-032 schema `1`, its constructor/financial validation, its
legacy digest meaning, and `PortfolioSnapshot` consumers remain unchanged.
Chat 8 §§6 and 78 and ADR-0018 govern this bounded implementation.

Evidence embeds the entire supplied C-032 snapshot and explicitly observed
account UUID, source string, source `VersionReference`, venue, operating mode,
and read/trade/withdraw/transfer permission observations. Context identities
and observations may be explicitly missing (`None`); permissions additionally
have typed `UNKNOWN`, `ALLOWED`, and `DENIED` observations. Known `DENIED`
observations are complete data, not failures of observation. No observation,
including `ALLOWED`, grants any permission to the platform or risk engine.

Assessment compares an explicitly supplied expected context to the observed
context and binds observed account/source/version to C-032. Unknown or
conflicting identities, missing/unknown permission observations, non-`VALID`
snapshots, future snapshot `as_of`/capture, or evaluation after `valid_until`
produce noncurrent results with explicit reason codes. Equality at capture
and expiry passes. Evaluation time must be explicitly timezone-aware and is
normalized to UTC; no wall clock is consulted. Independent-source
reconciliation is always `UNKNOWN`, even for otherwise current evidence.
Currentness describes only these supplied inputs, not external account truth,
privilege, risk acceptance, approval, readiness, or execution authority.

The evidence digest binds the complete snapshot (including its legacy
`content_sha256` and fixed contract/schema metadata) and all observed offline
metadata, excluding only the evidence's own digest. Verification recomputes
that binding before assessment; it does not authenticate the legacy digest,
the source, or provider truth. Money remains finite typed `Decimal` with
explicit currency and C-032 validation: no missing-to-zero conversion, FX,
balance inference, authoritative derived funds, or financial reconciliation
formula is introduced.

No persisted schema, codec registration, store, migration, API, integration,
network call, downstream wiring, execution, or approval path is added.
External completeness, independent-source verification, ingestion and all
consumer integration remain deferred; this scope does not complete live
account integration.

## Issue #103 (canonical issue; GitHub #105) — offline exposure and correlation

This profile adds only immutable, nonpersisted risk-package values and pure
deterministic calculations. It creates no `C-###` contract, stored artifact,
codec, API, database object, migration, consumer wiring, or architecture
change. The earlier embedded risk policy/configuration entry labeled Issue #103
is a separate retained implementation slice.

Exposure aggregation requires an explicit `VALID` C-032 account snapshot with
positive equity, a nonempty tuple of explicit C-075 position snapshots, one
nonblank caller-supplied venue per position, and an aware evaluation timestamp.
Every snapshot must belong to the same account, must not be future-dated, and
must remain fresh; equality at `valid_until` is accepted. Position and snapshot
identities must be unique. Invalid, incomplete, unpriced, malformed, missing
venue, or duplicate input fails closed rather than being omitted or zero-filled.
Repeated instruments are intentionally grouped, not discarded.

For each currency, asset, instrument, venue, and direction bucket, gross long
and gross short are retained separately; signed net is `gross_long -
gross_short`, and gross is `gross_long + gross_short`. Buckets retain their
currency, so unlike currencies are neither netted nor summed into a fictitious
portfolio-wide number. Same-currency concentration is `currency_gross /
account_equity`; per-asset concentration is each `(asset, currency)` gross
notional divided by account equity. Both use finite `Decimal` at precision 34
and half-even rounding and are not clamped to `[0, 1]`. Concentration in a
currency different from account equity is explicitly `UNKNOWN`
(`FOREIGN_CURRENCY_NO_FX`); no FX or currency conversion is inferred. These
observations are not thresholds, limit checks, loss/PnL formulas,
mark-to-market, or trading decisions.
The aggregation carries account/snapshot identity, exact position snapshot
IDs, evaluation time, and a canonical digest binding the supplied account,
sorted position/venue inputs, and evaluation time. That digest is a content
binding, not external authentication.

Pairwise analysis accepts only caller-supplied immutable, source/version and
SHA-256 input-digest-bound series of finite Decimal close-to-close log returns.
Each series digest is the canonical SHA-256 of its instrument ID, source ID,
`VersionReference`, and exact observation tuple.
The caller supplies an explicit inclusive aware-time window and minimum sample
count of at least three. Each series has a unique instrument identity and
strictly increasing timestamps. Each pair requires identical timestamp sets
inside the window. A mismatch returns `UNKNOWN` with `TIMESTAMP_MISMATCH`, no
value, and zero used samples for both correlation and beta; unmatched
observations are never silently dropped. Mismatches outside the explicit window
do not affect the calculation. There is no cleaning, resampling, interpolation,
forward-fill, or default window/count. Pearson correlation is sample covariance
divided by the product of sample standard deviations. Optional beta is sample
covariance divided by the sample variance of only the explicitly named,
supplied benchmark. Arithmetic uses Decimal precision 34 with half-even
rounding and is not annualized. Pearson results at most `1e-32` beyond
`[-1, 1]` due to rounding are corrected to the nearest boundary; larger
violations fail closed.

Results retain exact window, aligned sample timestamps/counts, each series'
source/version/content digest, and an input digest binding the series, window,
minimum sample count, and optional benchmark. Insufficient aligned samples,
unalignable inputs, zero variance, or zero benchmark variance return `UNKNOWN`
with an explicit reason, never numeric zero. Values are descriptive only: they
do not establish statistical confidence, independence, persistence, future
stability, authorization, a risk-limit result, or a trade decision.
Return-series digests provide deterministic content binding, not
authentication of source identity, external provenance, or market data.
Neither exposure nor return digests authenticate account truth.

C-033 `PortfolioSnapshot` and C-075 `PositionSnapshot` remain schema 1 with
their exact existing constructors, meanings, and consumers. This profile does
not populate, reinterpret, or change legacy C-033 correlation fields. It adds
no market/account/exchange lookup, external access, credentials, approval,
execution, FX, leverage/margin, pending-order, strategy-grouping, threshold,
loss/PnL, or mark-to-market behavior. No secrets or live-execution path are
introduced.

## Issue #104 (canonical issue; GitHub #106) — offline position sizing

`calculate_position_size(PositionSizingRequest)` calculates the existing C-036
schema 1 without changing its constructor, fields, consumers, or authority.
`SizingInstrumentTerms`, `SizingCosts`, and `PositionSizingRequest` are immutable
nonpersisted inputs, not new canonical contracts. There is no API, storage,
producer, exchange access, or runtime integration.

The caller supplies an explicit result ID, evaluation time, `RiskContext`,
matching valid account/portfolio snapshots, positive effective risk budget,
policy/configuration/budget/model versions, and a common assumptions-validity
window. The caller attests that window covers the supplied instrument, costs,
budget and selected volatility/Kelly inputs. All context references require
digests and explicit expiry. Snapshot IDs, schema, digests and expiry must
match their references; portfolio account/equity must match the supplied account.
Future or expired snapshots, embedded positions, assumptions or references
cannot produce a recommendation. Equality at expiry is accepted.

Only explicitly identified `LINEAR` instruments are supported. Quantity is
contract units, multiplier is base units per contract, price is quote per base,
and costs/margin are quote currency per contract. Entry/stop must conform to
the supplied tick, and stop direction must be valid for LONG or SHORT.
All money uses the account/instrument quote currency; FX is not inferred.
The caller supplies nonnegative round-trip adverse fee, slippage and funding
per contract (including explicit zero if applicable), positive initial margin
per contract, quantity min/max/step and maximum notional.

Per-unit stop loss is `abs(entry - stop) * multiplier`. Per-unit entry notional
is `entry * multiplier`. The five existing methods are:

- RISK_BASED: target quantity is effective budget divided by per-unit stop
  loss plus adverse costs.
- FIXED_NOTIONAL: target quantity is requested notional divided by per-unit
  entry notional.
- PERCENTAGE_OF_EQUITY: target notional is equity times the explicit fraction
  in `(0, 1]`.
- VOLATILITY_ADJUSTED: budget denominator is
  `max(per-unit stop loss, supplied volatility loss per unit) + adverse costs`.
  The reported maximum loss is this conservative loss basis times quantity,
  not a volatility forecast or guaranteed worst loss.
- FRACTIONAL_KELLY: target notional is equity times
  `fraction * (p - (1 - p) / win_loss_ratio)`. Probability is in `[0, 1]`,
  fraction is in `(0, 1]`, and payoff ratio is positive. Versioned caller
  estimates are required; only RESEARCH/BACKTEST is allowed. A nonpositive
  edge returns FAILED/NO_TRADE, never a fallback method.

Every method is capped by effective budget, maximum quantity, maximum notional
and available free margin. Quantities are rounded down to step multiples
anchored at zero, never up to minimum; an infeasible minimum returns no trade.
Budget above account equity is rejected because C-036's account-risk ratio
cannot represent a loss fraction above one. The caller must have already
reduced the effective budget for policy hierarchy and consumed/open risk;
this calculator does not evaluate that hierarchy or authenticate the budget.

Arithmetic uses an isolated Decimal precision-34, half-even context. Unit
loss/notional/margin and final stepped amounts must be exactly representable;
otherwise calculation raises `RiskContractError`. Step counts and target
calculations round down, and Kelly's losing-probability term rounds up.
Every final amount is checked against its cap without tolerance or upward
rounding. Account risk is reported loss/equity, half-even at precision 34.
Capped notional/percentage/Kelly targets and volatility budget-derived targets
(including step reductions) yield WARNING with `REQUESTED_TARGET_REDUCED`,
not silent target alteration.

Malformed inputs raise `RiskContractError`; missing/currentness failures
yield INSUFFICIENT_DATA and deterministic constraint failures yield FAILED,
with explicit reasons and no recommended size/notional/margin/loss.
Failed expired evidence produces a result expiring at evaluation time, never
a PASSED result with refreshed validity. The result digest is canonical SHA-256
of `{"request": request, "result": result fields except content_sha256}`.
It binds exact versions, context, inputs and outputs, but authenticates neither
source identity nor external completeness.

No volatility/Kelly estimation, nonlinear instrument model, leverage selection,
liquidation, portfolio-impact decision, stop recommendation, approval, order
construction or execution is introduced. C-036 PASSED is a sizing observation,
not a risk-policy pass or trade authorization. Later leverage (#109),
liquidation (#110), portfolio impact (#111), proposal (#113) and revalidation
(#114) work retain their own responsibilities.

## Issue #105 (canonical; GitHub #107) — offline stop-loss assessment

`calculate_stop_loss_assessment(StopLossAssessmentRequest)` produces the
existing C-078 schema `1` without changing its constructor, fields, meanings,
consumers, or authority. The request and its immutable structural, volatility,
and liquidation evidence values are nonpersisted inputs, not new canonical
contracts. The calculator is pure and offline; it adds no codec, persistence,
API, database, migration, external lookup, or runtime integration.

The request explicitly binds a result UUID, evaluation time, `RiskContext`,
matching C-032/C-033 snapshots and their source versions, model/policy/
configuration versions, effective maximum-loss budget, proposed quantity,
entry/stop, linear instrument terms, adverse costs, gap displacement and
version, policy minimum stop distance, and an assumptions validity window.
The caller has already reduced the effective budget for policy and consumed
open risk; the calculator neither resolves policy hierarchy nor authenticates
that budget. Account/portfolio identity, equity, currency, schema, content
digest, source version, timestamp and expiry must agree with the context and
caller-supplied evidence. C-021, C-028 and C-070 references accept registered
schemas `1` and `2`; C-023, C-032 and C-033 references require schema `1`.
Unknown schemas fail closed. All references require a digest and expiry;
version-qualified identities are preserved without payload down-conversion.
Evaluation at an expiry boundary is accepted. C-078 output remains schema `1`.

Only the existing `SizingInstrumentTerms` and `SizingCosts` linear inputs from
issue #106 are consumed. Quantity is in contract units; multiplier is base
units per contract; prices and gap displacement are quote currency per base
unit; fee, slippage and funding are adverse quote currency per contract.
Entry, stop, multiplier, tick, step, quantity bounds and maximum notional are
validated explicitly. Entry and stop must be tick-conforming; quantity must
be within minimum/maximum bounds and an exact step multiple anchored at zero.
No FX, nonlinear instrument model, exchange lookup, stop movement, rounding,
or quantity adjustment is performed.

LONG requires `stop < entry`; SHORT requires `stop > entry`. The result
includes absolute stop distance and `distance / entry`, with ratio arithmetic
at fixed Decimal precision 34, half-even. C-078 `RatioValue` cannot represent
a ratio above one, so the exact distance is compared with entry before ratio
division; out-of-range ratios fail closed even if rounding would yield one.
An explicit, version-bound policy minimum distance and
caller-supplied, versioned volatility minimum-distance threshold are both in
the request's explicit `price_unit_currency` and are compared to actual
distance. The volatility value is an input threshold, not an estimated
volatility statistic.

Structural alignment requires current caller-attested C-023 invalidation
evidence with a priced inclusive lower/upper acceptable-stop interval, exact
strategy-version and risk-context references, and matching asset, instrument,
and side. A bare boolean is not evidence; unpriced/qualitative invalidation is
not evaluated. The interval is a materialized boundary, not a claim that the
calculator evaluates every C-021 strategy rule. Leveraged positions require
current, versioned caller-supplied liquidation price and nonnegative
stop-to-liquidation buffer evidence. Liquidation must be beyond the stop in
the adverse direction and the buffer must be met. No-liquidation
nonapplicability passes only with explicit caller-attested fully funded spot
evidence. Unknown applicability, missing leveraged liquidation price, or
stale evidence cannot pass.

For valid same-currency inputs, maximum loss is calculated exactly at isolated
Decimal precision 34:

`quantity * ((abs(entry - stop) + adverse_gap_displacement) * multiplier + fee_per_unit + slippage_per_unit + funding_per_unit)`

Costs must be nonnegative and explicit, including explicit zero values.
Adverse gap displacement is additional price movement and is not an
already-cost-inclusive aggregate. Monetary arithmetic that cannot be
represented exactly at precision 34 raises `RiskContractError`; budget
comparison has no tolerance or loss clamp. The estimate is bounded by the
supplied assumptions, not a guaranteed maximum market loss.

`PASSED` requires all evidence to be present/current and structural,
volatility, liquidation, instrument, quantity, distance, notional, and hard
loss-budget checks to pass. Deterministic constraint breaches are `FAILED`;
missing, stale, future, or unknown evidence is `INSUFFICIENT_DATA`. If the stop
is missing or directionally invalid, C-078 leaves the stop and derived fields
unset to preserve its constructor invariant; callers must retain the original
request alongside the result. The canonical result digest binds the complete
request, assumptions, versions, reason codes, and all C-078 output fields
except its own digest. `valid_until` is bounded by the earliest applicable
context, snapshot, source, assumption, strategy, volatility, and liquidation
expiry; an incomplete/stale assessment is valid only at evaluation time.
The existing C-078 `cost_assumptions` field retains only the supplied
`SizingCosts` version; gap, instrument, policy, and other request versions
remain bound by the complete request digest. Hashes bind supplied content but
do not authenticate external truth.

The assessment validates only stop-specific inputs. It does not generate a
stop, estimate volatility, evaluate all strategy rules, size a position,
calculate leverage/liquidation, decide portfolio impact, approve risk, or
authorize approval/execution. A sizing pass does not imply stop validity, and
a stop pass is not overall risk approval or execution authority.

## Issue #107 — offline leverage and margin assessment

C-076 `LeverageAssessment` remains schema `1` with its exact constructor,
fields, meanings, consumers, and authority. The pure
`calculate_leverage_assessment(LeverageAssessmentRequest)` reuses
`PositionSizingRequest`, recalculates C-036 with `calculate_position_size`, and
returns the existing C-076 result. `LinearMarginRuleEvidence` and
`LeverageAssessmentRequest` are immutable nonpersisted inputs, not new
canonical contracts. No codec, API, database, migration, external lookup, or
runtime integration is introduced.

The request binds a result UUID and evaluation time; the exact sizing request;
requested leverage; explicit policy, account, venue, and post-trade gross
leverage caps; margin mode; minimum remaining free margin; incremental
reserved quote-currency cost; and caller-attested, versioned margin-tier
evidence. The sizing request's explicit model/policy/configuration versions and
common assumption-validity window remain bound in full. There is no default,
policy hierarchy resolver, clamping, or override path. Material edits require
a fresh request and assessment.

Only LINEAR models and matching explicitly supplied CROSS or ISOLATED
incremental margin rules are supported. Rule evidence binds venue, instrument,
account and exact mode, applicable inclusive gross-notional tier bounds,
initial/maintenance rates, version, and validity. The caller supplies one
applicable tier; the calculator does not query or select venue tiers. No
offsets, netting, hedging benefit, collateral conversion, FX, or liquidation
behavior is inferred.

The calculator requires current, matching C-032/C-033 snapshots and complete
valid C-075 positions, rejects duplicate snapshot/position identities, sums
absolute position notionals, and checks that this gross sum agrees with C-033.
An explicitly valid empty position tuple represents zero exposure only when
C-033 gross exposure is zero. It requires positive matching equity and uses
both available balance and free margin. Account/source assertions and supplied
rule content remain caller-attested; this does not authenticate exchange rules,
reconcile the external account, reconstruct balances, or estimate collateral
haircuts.

For recomputed C-036 notional `N` and proposed margin `M`, notional and margin
are verified against exact quantity/instrument terms. Required initial margin
is `max(M, N / requested_leverage, N * initial_margin_rate)`; only the
division is rounded upward at Decimal precision 34. `M` must cover that
requirement. Maintenance margin is the incremental `N * maintenance_rate`;
effective leverage is `N / M`. Post-trade gross leverage uses absolute
existing gross exposure plus `N`, divided by matching equity. Leverage caps
are checked by exact cross multiplication. `M` plus the explicit incremental
reserve must fit available balance and leave the minimum free-margin buffer.
Only the required-margin division and reported ratios are rounded upward;
unrepresentable arithmetic raises `RiskContractError`.

Hard breaches yield `FAILED`; missing, stale, future, or unknown required
evidence yields `INSUFFICIENT_DATA`; upstream sizing warnings propagate, and a
hard failure dominates. Failed/insufficient results do not carry numeric
recommendations. The digest binds the complete request, recomputed C-036
evidence, and C-076 output excluding its own digest; it proves content binding,
not source authenticity. Validity is bounded by upstream and rule expiries;
expiry equality is valid. C-036/C-076 passes are component observations only,
not overall risk acceptance, human approval, or execution authority.

## Issue #110 — offline supplied liquidation-estimate assessment

C-077 `LiquidationAssessment` remains schema `1` with its exact constructor,
fields, meanings, consumers, and availability constraints. The pure
`calculate_liquidation_assessment(LiquidationAssessmentRequest)` recomputes the
exact supplied `LeverageAssessmentRequest` through
`calculate_leverage_assessment`. Its immutable estimate, threshold, cost, and
request values are nonpersisted inputs, not new canonical contracts. No
liquidation formula, API, codec, persistence, migration, external adapter, or
runtime integration is introduced.

Only current caller-attested LINEAR evidence is supported. It binds the exact
request and C-036 sizing quantity; context, entry, stop, side, instrument,
venue, account and portfolio snapshots, margin mode, source identity, formula
and exchange-constraint versions; and aware as-of/expiry times. Formula and
constraint digests bind declared content but do not authenticate the source or
verify an exchange formula. Missing/unknown formula inputs, incomplete CROSS
account evidence, stale/future/mismatched estimate basis or source context, and
unsupported cost treatment are unavailable. ISOLATED and CROSS evidence are
never substituted. The function does not infer a liquidation price.

Threshold inputs are explicit, versioned quote-price assumptions: minimum
entry-distance ratio, absolute stop buffer, and normal/stress adverse
displacements. Fee/funding reserves are nonnegative, currency-matched,
versioned, and accepted only when the caller explicitly attests they are
already included in the supplied estimate. Any treatment needing a price
adjustment is unavailable; reserves are not subtracted and zero is never
inferred. LONG and SHORT comparisons use the adverse direction, positive
entry-distance and stop-clearance, exact threshold comparisons, and
entry-denominated C-077 ratios. Equality meets a threshold; liquidation at or
inside the stop is a hard failure. If either distance is non-positive or
outside the representable C-077 range, availability is `UNAVAILABLE` and all
three estimated numeric fields are omitted. A known wrong-side or at/inside-
stop hard failure takes precedence over `INSUFFICIENT_DATA`; otherwise a
representable current estimate that breaches a distance or buffer threshold
remains `AVAILABLE/FAILED`.

Current matching C-021/C-028/C-070 references (schema 1 or 2) and exact
C-032/C-033 schema-1 snapshot references with digests and expiries are
required. Known hard failures dominate missing evidence, upstream FAILED or
INSUFFICIENT_DATA is never upgraded, and upstream WARNING plus numeric evidence
propagates. NOT_APPLICABLE is not treated as PASSED; there is no fully-funded
Spot resolver. A representable current estimate with a distance or buffer
threshold breach remains `AVAILABLE/FAILED`; wrong-side, at/inside-stop, or
unrepresentable distances are `UNAVAILABLE`, with no estimated numeric
fields, and a known hard failure takes precedence over insufficiency. The
digest binds the complete request, recomputed C-076
assessment, and C-077 output excluding its own digest; it proves content
binding only. Validity is bounded by all related upstream evidence and
assumption expiries; equality is current. No result grants overall risk
acceptance, approval, or execution authority.

The supplied estimate embeds the exact liquidation-cost evidence as its
`cost_basis`. Missing cost binding is unavailable; changed amounts, treatment,
version, currency or timestamps cannot reuse the old estimate. Invalid price,
venue, quantity or unit evidence cannot produce a passing relationship label.
The shared sizing precheck distinguishes absent snapshot digest/expiry from a
known conflicting value: missing provenance remains insufficient, while known
identity/schema/digest/expiry mismatches still fail. No canonical constructor
or schema changes accompany this dependency correction.

## Issue #108 — offline take-profit / risk-reward assessment

C-079 `TakeProfitAssessment` remains schema `1` with its exact constructor,
fields, meanings, consumers, and authority. The pure offline
`calculate_take_profit_assessment(TakeProfitAssessmentRequest)` reuses the
existing C-079, C-078, C-036, `TakeProfitTarget`, `SizingCosts`,
`SizingInstrumentTerms`, and `RiskContext` contracts. Its immutable request
and per-target bound values are nonpersisted inputs, not new canonical
contracts; there is no codec, API, database, migration, external lookup, or
runtime integration.

The request binds a result UUID and evaluation time; an exact
`StopLossAssessmentRequest` that is recalculated by
`calculate_stop_loss_assessment`; the typed current C-036 result; context and
entry; immutable ascending-sequence targets; a current priced bound per
target; explicit `SizingCosts` with a version per target; a positive explicit
minimum risk-reward ratio and version; and model/assumption versions and a
validity window. The stop must pass. C-036 must be a current schema-1
`PositionSizingResult` in the same context and its recommended quantity,
stop distance, and instrument/cost assumptions must match the stop inputs.
Notional and initial margin are checked against the exact entry, multiplier,
quantity and instrument terms, including the notional cap and available margin.
All supplied sizing money uses the quote currency; sizing min/max/step bounds
match the instrument and nominal loss cannot exceed the sizing risk budget.
These checks also apply to warnings; missing bounded outputs remain unknown.
Its nominal maximum loss plus the exact supplied adverse-gap adjustment must
match recomputed C-078 maximum loss. A C-036 warning is retained as a C-079
warning; missing or stale evidence is `INSUFFICIENT_DATA`, and hard failures
take precedence over missing data and warnings.

Input target `expected_profit` must be unset, including zero; this calculator
computes it. Targets must sum to exactly one allocation. LONG targets are strictly
ascending above entry; SHORT targets are strictly descending below entry.
Every target price conforms to the supplied instrument tick. Each allocated
quantity (sizing quantity times target allocation) must satisfy the
instrument's minimum, maximum, and step bounds without adjustment. For each
target, directional gross profit is reduced by that target's explicit
per-unit fee, slippage, and funding from versioned `SizingCosts`; no costs or
price data are inferred. A versioned minimum R:R is checked by exact
cross-multiplication against the recomputed C-078 maximum loss; the displayed
ratio is rounded downward at precision 34 and is not used as the threshold
authority.

Each target also requires current caller-supplied priced bounds with exact
C-021 strategy, C-023 invalidation, `RiskContext`, asset, instrument, side,
and sequence lineage. C-021/C-028/C-070 schema 1 and 2 references are
accepted through explicit dispatch; other referenced contracts retain their
registered schema requirements. Expiry is the earliest applicable request,
context, stop, sizing, and target-bound expiry. The result digest canonically
binds the complete request and all C-079 result fields except the digest.
Callers retain the exact nonpersisted request alongside the C-079 result.
Arithmetic uses an isolated precision-34, half-even Decimal context; exact
operations are trapped and unrepresentable values raise
`RiskContractError`.

No sizing, portfolio-policy resolution, approval, execution, or broader risk
decision is introduced. C-079 is an assessment only, not a trade
authorization; all market/strategy bounds and source truth remain
caller-supplied and unauthenticated.

## Approval scope and change control

- Registry approval establishes cross-domain semantics and ownership; schemas and implementation artifacts are intentionally deferred.
- Breaking changes require impact analysis, migration/version strategy, architecture review, and explicit human approval.
- Historical contract meaning is never silently rewritten; corrections are additive/superseding with provenance.
- `SignalCandidate` is never an order, `Signal` never bypasses qualification, and `ApprovalDecision` remains bound to exact immutable configuration.
- Risk, approval, safety, idempotency, reconciliation, learning-governance, and fail-closed boundaries remain mandatory.
- Open technology/provider choices remain unresolved per [`14-open-decisions.md`](./14-open-decisions.md).

## Deferred consistency work (out of scope for this issue)

- Align non-registry artifacts that still use deprecated or context-local names with canonical names/aliases above (without changing semantics).
- Resolve cross-artifact `TradingReadinessState` vocabulary drift (`01-domain-contract-registry.md`, `08-state-machine-registry.md`, Chat 10) through governed impact analysis and ADR/human approval before any semantic harmonization.
- Add schema-level contract definitions and compatibility tests in later implementation phases.

## Validation evidence for this update

- Existing IDs `C-001`–`C-060` preserved and unique.
- New IDs appended sequentially `C-061`–`C-100`, unique and not reused.
- Every explicit Chats 2–13 required name has a disposition in this document.
- Every newly registered contract includes authoritative producer, primary consumers, and safety-relevant invariant.

## Issue #111 — offline portfolio impact and concentration limits

`calculate_portfolio_impact(PortfolioImpactRequest)` produces existing C-080
schema 1 without changing its fields, constructor, consumers or authority.
Immutable internal basis, policy, position/classification, correlation-scenario
and liquidity evidence values are nonpersisted inputs, not new C-### contracts.
Every evidence value binds the exact leverage/stop request basis, an explicit
version and an aware validity window. No service, API, codec, database,
migration, provider access or runtime integration is added.

The calculator recomputes C-036, C-076 and C-078 and checks their common account,
portfolio, context, entry, stop, quantity, instrument, costs and policy/configuration
basis. Proposed notional/margin come from sizing; proposed risk comes from the
passed or explicitly failed stop observation's calculated cost/gap-inclusive
loss. Any upstream failure/insufficiency cannot become a pass; warnings retain
numeric observations. If essential evidence is absent, the function raises a
specific RiskContractError rather than fabricating required C-080 buckets.

Existing positions require exact one-to-one snapshot coverage, current matching
account/source/unit data, explicit venue, version-qualified strategy and regime,
correlation scenario memberships and explicit nonnegative open-risk amounts.
Existing nonempty exposure aggregation reuses #105; genuine empty portfolios
have an explicit zero total bucket without a synthetic position. Recomputed
gross and signed net must agree with C-033. Before/after buckets retain gross
notional and risk by total, asset, strategy, regime, scenario, venue/instrument
and direction. Short exposure does not cancel gross risk. Strategy group keys
bind C-021 entity/schema/content identity, excluding reference expiry; regime
keys bind the full supplied VersionReference.

Correlation scenarios are caller-attested assumptions with instrument coverage,
methodology, version and validity, not evidence of empirical independence or
stable correlation. Overlapping scenario buckets count each position once per
group and once in total. Missing membership, scenario coverage or group cap
cannot grant a pass. Liquidity capacity is explicitly a versioned gross-exposure
capacity under supplied assumptions at the fully bound snapshot/entry basis;
it is not raw order-book depth, measured execution quality or an execution guarantee.

The explicit effective policy applies HARD before/after gross, absolute-net,
gross-leverage, margin-utilization, free-margin, current-drawdown, total-risk
and asset/strategy/regime/scenario concentration checks. Group notional is
compared with equity times its cap before division; no default cap, netting
benefit or policy hierarchy resolver is supplied. Position open-risk sums plus
C-033 pending risk plus C-078 proposal loss consume the total budget. A breached
budget leaves remaining_risk_budget unset, never zero-clamped. Nonzero pending
risk remains in total observations but its unknown notional/group attribution
prevents PASSED; the positive profile requires explicit zero pending risk.

Margin utilization uses C-032 used margin, adding C-036 proposed margin after.
Remaining free margin subtracts proposed margin and the exact C-076 incremental
reserve once. Current marks/equity are static: before/after drawdown retains
C-033 current drawdown without claiming simulated fills, future PnL or stress
projection. Stress modeling remains #112. Recomputed upstream values and all
supplied evidence/output bind the canonical result digest; the digest proves
content binding, not source authenticity, complete accounts, classifications,
liquidity or guaranteed losses.

Arithmetic uses isolated Decimal precision 34. Monetary sums/products and
threshold cross-products must be exact or raise RiskContractError. Descriptive
#105 aggregation retains its own rounding context; the policy calculator never
uses rounded concentrations for acceptance. Reported notional/risk/margin ratios
round upward and free-buffer ratios downward. C-080 RatioValue remains [0,1]:
unrepresentable genuine values or missing mandatory exposure information raise
explicit errors, without schema changes, placeholders, omission or clamping.
Known HARD breaches dominate missing evidence and warnings; otherwise missing
policy/cap/scenario/liquidity evidence yields INSUFFICIENT_DATA. All relevant
expiry boundaries constrain the result; equality at expiry is current.

No optimizer, empirical correlation/beta estimator, FX/collateral conversion,
close/reduce/netting model, source authentication, order/approval/risk-proposal
workflow or execution authority is introduced. C-080 is a bounded offline
component assessment, not overall trading readiness or live portfolio integration.

## Issue #112 — offline supplied stress and finite-path ruin assessment

`calculate_stress_assessment(StressAssessmentRequest)` recomputes the exact
#111 portfolio request and produces unchanged C-081 schema 1. Its immutable
policy, projection and net-PnL path inputs are nonpersisted helper types, not
new canonical contracts. All inputs bind the complete portfolio basis, source,
scenario/cost versions and aware validity windows. Known upstream failures,
insufficiency and warnings cannot become an overall pass.

Required scenario types are explicit: RISK_OF_RUIN plus at least one of
VOLATILITY, GAP, LIQUIDITY, FUNDING or CORRELATION. Supplied materialized
projections must cover every existing/proposed instrument with numeric shocks
and units, explicit included-cost assumptions, loss, margin and minimum
liquidation distance. This assessor does not derive valuations from shocks or
authenticate caller-supplied assumptions. Missing/currentness/lineage evidence
prevents a pass; missing required types appear as unavailable scenarios with
unset numeric values. Zero liquidation distance is always a hard breach.
For these non-ruin adverse projections, included cost reserve cannot exceed total
projected loss; favorable PnL cannot offset the declared included reserve. Signed
net-PnL ruin paths retain their separately declared semantics.

For current equity E, current drawdown d and projected loss L, fixed-high-water
mark drawdown is d + (1-d)*L/E. Exact cross-products check loss, drawdown,
margin utilization against E-L and liquidation-distance limits before display
rounding. Exhausted equity fails; unrepresentable drawdown stays unset rather
than being clamped. Worst loss, drawdown and margin are independently available
only when every required scenario supplies that metric.

`calculate_ruin_observation` reports typed finite-sample path/hit counts and a
conditional observed frequency, not calibrated probability or trading
confidence. Immutable equal-horizon paths contain signed net quote-PnL
increments, including caller-declared costs. Any prefix reaching the explicit
capital floor counts as a hit even if capital later recovers. Empty,
undersized, expired or invalid evidence never supplies a zero-risk frequency.
Hit thresholds use exact counts; reported frequency rounds upward. Maximum
path loss is measured against initial equity, not a dynamically rising peak.
The C-081 digest binds the typed observation; human-readable diagnostics are
not an authoritative probability field. C-081 gains no probability field.

Ruin paths retain static planned margin and explicitly report path liquidation
as NOT_MODELED_FOR_PNL_PATHS. Separately required stress projections supply
liquidation-distance evidence. C-072 schema 2 remains observation-only under
ADR-0024 and is not accepted or wired into Risk. No Monte Carlo generator,
market-price simulator, source authenticity guarantee, exchange liquidation
formula, policy resolver, API, execution or approval authority is introduced.

Arithmetic uses isolated Decimal precision 34 with exact sums/products or an
explicit RiskContractError; reported drawdown/frequency round conservatively.
Bounds are 128 supplied projections, 10,000 paths and 1,000,000 increments.
Canonical digests bind full input/output content without authenticating sources.
Missing cost/shock metadata permits rejection from known breaches only; numeric
outputs remain unavailable. Foreign money is rejected even with other incomplete
evidence. All upstream and supplied evidence expiries constrain results. Focused tests
cover these component semantics; this does not claim live integrated readiness.

## Issue #113 — offline risk proposals and immutable replay snapshots

`risk.proposals.build_risk_proposal(RiskProposalRequest)` reuses the existing
C-036/C-076/C-077/C-078/C-079/C-080/C-081 calculators and emits unchanged C-034,
C-035 and C-082 schema 1 objects. It accepts no supplied aggregate PASS or
assessment/decision. Exact request bases, evaluation time and recomputed sizing
must agree. Caller-supplied references bind signal, validation, strategy,
account/portfolio, C-024 v1/v2 evidence and C-002 market identity/content/expiry;
they are not authenticated source resolution or a qualification decision.

The nonpersisted frozen RiskProposalSnapshot bundles source inputs and proposal.
Its account/portfolio views reuse existing C-032/C-033 values; its trade view
retains the exact immutable requests, parameters, policy/configuration/model
versions, assumptions and evidence. Canonical digests bind these inputs and the
nested assessment/decision/output. Replay is deterministic; hashes bind content,
not source authenticity or profitability. Initial revision is 1; explicit rebuilds
supersede a supplied prior proposal at revision + 1 with new proposal, assessment
and decision identities. No historical object is mutated; persistent identity
uniqueness and source retrieval are outside this offline component.

Hard vetoes dominate insufficiency, then warnings; required references cannot
silently expire or lack provenance while passing. Checks retain prefixed unique
limit identities and reasons. Proposal lifetime is bounded by all component and
reference expiries and requested TTL. Missing mandatory canonical amounts retain
explicit contract-error behavior; no placeholders or schema reinterpretation.
In particular, C-034 requires its maximum_loss to match C-036, so a differing
C-078 gap/cost-inclusive loss is explicitly rejected rather than understated.
Supply a coherent conservative common loss basis before constructing a proposal.

This is research-only assembly. Risk-state labels are explicit versioned policy
metadata, not inferred probabilities. Mandatory constraints and a trade-parameter
edit whitelist preserve approved=False, executable=False and
execution_authorized=False. No persistence/codec/API/UI, provider access,
qualification/robustness integration, policy resolver, human approval or execution
is added. #114 owns material-change triggers, invalidation and revalidation.
Only proposal-focused tests and changed-file checks are run locally; required
Product/Governance CI remains unchanged.


## Canonical issue 112 / GitHub #114 — offline risk revalidation

`risk.revalidation.revalidate_risk_proposal(RiskRevalidationRequest)` detects
material changes to an immutable #113 snapshot and rebuilds all risk components
through `build_risk_proposal` exactly once. C-083 `RiskRevalidationResult` stays at
schema 1 with its existing constructor and trigger vocabulary. Account and trade
identity must remain the same; the replacement must explicitly link the original
proposal and supply distinct proposal/assessment/decision identities. Backdated
evaluation is rejected. Material source changes and expired original proposals
require a new revision; unchanged inputs raise `RISK_REVALIDATION_NOT_REQUIRED`
before any rebuild. Expiry equality remains current.

Detection retains economic values, source identities/hashes/versions, evidence
windows, policy/configuration/assumptions and trade parameters. Calculation IDs,
previous linkage and evaluation clocks are omitted from material comparison.
Derived C-036 and ruin-request binding hashes are normalized so clock-only
refreshes do not manufacture material changes; ruin binding hashes are verified
before normalization and the full path payload remains compared. Unclassified
material configuration/evidence edits conservatively trigger POLICY and are
reported as calculation_assumptions. Full original inputs and replacement outputs
remain bound by the result digest; normalization does not alter replay evidence.

`RiskRevalidationSnapshot` is an immutable, nonpersisted source/result/replacement
bundle. It explicitly invalidates prior risk progression without mutating the
historical snapshot. REJECT maps to FAILED, PASS/PASS_WITH_WARNING to PASSED
(with warnings retained), and other verdicts to INSUFFICIENT_DATA. Validity comes
from the rebuilt proposal; missing mandatory evidence and incompatible common
loss bases retain #113's explicit contract errors. Risk acceptance supplies no
human approval or execution authority: approved, executable and execution_authorized
remain false. No persistence, API, provider access or new dependency is added.

This slice handles supplied research risk inputs, not live readiness or approval
state. Existing human approvals are never transferred to a replacement revision.
Approval-context integration belongs to GitHub #115–#119 and readiness/safety to
#129–#130; C-083 schema 1 is not reinterpreted to claim those capabilities. Local
validation is limited to revalidation-focused tests and changed-file checks;
required Product/Governance CI remains unchanged.


## GitHub #86 / canonical 084 — ADR-0030 study-policy foundation

`validation.qualification_study_v3` adds frozen dataset pins, study-policy values
and `QualificationStudyProtocolV3`, an internal supporting value for the future
C-028v3 bridge. This does not register or issue a C-028v3 result. C-028v2,
C-025v2, C-070v2 and all observation contracts remain unchanged.

The protocol binds exact strategy schema/semantic version/content, parameters,
configuration, method/build, costs, native string dataset IDs/versions and
manifest digests, Spot scope, evaluation window, declared freeze/access/expiry
boundaries and every statistical-policy field. Pure structural checks reject
ambiguous/nonfinite units, malformed references, invalid windows, duplicate or
unordered dataset pins and noncanonical content identity. Dataset pins are
bounded to 16; this is a metadata resource bound, not a statistical sample limit.
Canonical SHA-256 and deterministic UUIDv5 bind all values; changed policy or
source pins require a new identity. No numerical policy defaults are supplied.

Quote-currency expectancy per resolved trade and normalized-R expectancy are
separate units. Drawdown is an equity-peak fraction; rates are fractions rather
than percentages. Effective-sample/dependence/uncertainty, risk, robustness,
selection and return-basis methods are explicit versioned references. Naming a
method does not implement or validate it. The issuer must later resolve the
actual data/manifests, strategy/configuration, cost objects and method outputs.

Declared freeze/access timestamps are caller claims, not trusted journal
receipts or proof of precommitment. Structural validity, content hashes and a
reference confer no source authenticity, gate PASS, qualification or trading
authority. Qualification/execution flags stay false. Existing lineage encoding
and qualification allowlists reject this internal protocol as authoritative
input. No codec, persistence/retention, API, provider, dependency or migration
change is included. Verified result issuance, compatible result/consumer types,
trusted freeze/access verification and production wiring remain under #86.

Validation is limited to study-focused tests and changed-file quality checks.
This foundation does not close #86/#299 or pass the Spot operational gate.


## GitHub #86 / canonical 084 — C-028v3 result and closed codec

ADR-0030 adds `QualificationValidationResultV3` in
`validation/qualification_result_v3.py` and a standalone closed codec in
`validation/qualification_result_codec_v3.py`. This is the structural result
boundary, not a verified statistical issuer or production qualification path.

The frozen result embeds the exact C-023 candidate, C-024v2 package and
content-addressed study protocol. Strategy schema and semantic versions remain
separate; candidate/package scope, IDs and digests must agree with the protocol.
Declared freeze/journal references and holdout-access, as-of, creation and expiry
times are explicit. Result validity is bounded by the protocol, candidate,
package and all gate windows. Canonical SHA-256 and UUIDv5 bind the content.

Each mandatory gate appears once in canonical order with explicit typed source
and method pins, criterion, reasons, outcome and validity. Research-selection
is mandatory; calibration is included only when the frozen policy requires it.
FAIL dominates INSUFFICIENT_VALIDATION. Structural PASS requires every declared
mandatory gate PASS and coherent nonmissing policy metrics. Known rate,
expectancy and drawdown breaches must retain FAIL. Raw sample is an integer;
effective sample cannot exceed it. Rates/drawdown are Decimal fractions;
expectancy has an explicit quote-per-resolved-trade or normalized-R unit bound
to policy. Uncertainty binds interval, confidence, effective sample, dependence
and method/source identities. Historical risk uses historical evidence; no
current-trade C-070/C-035 dependency is introduced.

The codec uses canonical-json-v1 / wire-1 with C-028 schema 3 and rejects
unknown fields/versions, altered fixed metadata/content, noncanonical scalars
and legacy coercion. Existing C-028v1/v2, observation contracts, central lineage
allowlists, retention and qualification consumers are unchanged. Legacy
qualification rejects the new result as unsupported, yielding no qualification.

Source references and declared outcomes are not authenticated evidence. Even a
coherent synthetic PASS grants no qualification, approval or execution authority;
all three flags are false. Real source resolution/replay, trusted freeze/access
receipts, statistical issuance, compatible C-025/C-070 consumers, persistence
and API wiring remain required under #86. No provider, dependency, migration or
execution change is included. Focused result/codec tests cover the new boundary;
#86 and #299 remain open and the Spot operational milestone is not complete.


## GitHub #86 / canonical 084 — C-025v3 / C-070v3 structural consumers

Accepted ADR-0030 adds `SignalQualificationV3`, `SignalLineageV3` and `SignalV3`
in `strategy/qualification_consumers_v3.py`, with a standalone closed codec in
`strategy/qualification_consumer_codec_v3.py`. These are the remaining
first-stage consumer formats, not verified issuance or production wiring.

C-025v3 embeds the exact C-028v3 and derives its candidate, C-024v2 package and
C-021 semantic-version/content references. It maps PASS to QUALIFIED, FAIL to
REJECTED and INSUFFICIENT_VALIDATION to INSUFFICIENT_EVIDENCE; it invents no
WATCH or HIGH_EVIDENCE promotion. Reasons remain in the full validation result.
Evaluation and expiry are explicit UTC times bounded by the exact upstream
candidate/package/protocol/result validity. Canonical SHA-256 and deterministic
UUIDv5 bind every field; status and references cannot be caller overrides.

C-070v3 requires that declared qualification PASS, exact StrategyVersionV2 and
package-bound MarketContextV5. Its scope, direction, evidence/quality IDs,
lineage, regime, conflict and uncertainty IDs are derived from those objects.
The actual strategy schema 2, semantic version/digest and supported scope must
match. Expiry cannot outlive qualification, validation, candidate, package,
context or regime; source/assessment times cannot be future-dated.

The preserved `parameter_set` surface is the C-021 semantic-version reference,
as in C-070v2. For schema 3, `configuration` references the full frozen study
protocol, including its rule policy and separate backtest parameter/configuration
pins. No historical artifact or reference is relabelled. `regime_id` is proved
from the exact context's typed C-005, never supplied as an unrelated UUID. The
protocol's declared regime string remains a separate method-policy input; this
slice does not invent an authoritative C-005 label/mapping.

`market_context_document` stores the existing canonical C-006v5 lineage-codec
envelope, retaining assessment discriminators needed by its closed reader. The
typed `market_context` property decodes that exact document. This reuses C-006's
approved codec rather than weakening its discriminator rules or introducing
dynamic deserialization. Source identity still matches the package's existing
canonical context digest. The outer codec is canonical-json-v1 / wire-1 with
explicit C-025 or C-070 schema 3, closed fields and bounded document size.

These are immutable structural values. Synthetic QUALIFIED/PASS fixtures confer
no qualification, approval or execution authority; all three flags remain false.
Verified source/journal replay, gate/statistical issuance and research-selection
completeness remain required before real qualification. Existing strategy,
lineage/retention, lifecycle, NO_TRADE, freshness, API and risk readers retain
their schemas and reject these unsupported versions. No provider, dependency,
migration, persistence or execution change is included. #86/#299 remain open
for the issuer, approved retention, runtime integration and operational evidence.
Local validation is limited to consumer-focused tests and changed-file checks.

## C-107 — Personal Spot research decision journal (ADR-0031)

C-107 schema 1 `ResearchDecisionJournalEntry` is an append-only local user
declaration tied to an exact retained C-026v2, C-023v1 or C-070v2 and its
C-006v5 Spot context. UUIDv5/content identity uses canonical-json-v1 and the
explicit journal namespace; every changed fact produces a different identity.
Source observation preserves recorded projection, reasons, times and the
complete typed lifecycle event digest when present. Historical/expired sources
remain historical. `declared_at` and server `recorded_at` are separate; a
backdated claim never establishes prospective recording.

The only declared actions are ABSTAIN and EXTERNAL_TRADE_INTENT. Identity is
LOCAL_SESSION_UNAUTHENTICATED; trade facts are unverified and all qualification,
approval and execution flags are false. This is not C-044 TradeOutcome or
C-045 Experience. It has no trading, learning-promotion or statistical authority.

The existing PostgreSQL lineage store retains closed C-107v1 payloads and their
exact references, plus an immutable unique profile/request-ID index. Identical
retry returns the original; changed content under that key conflicts. Corrections
append exact parent references and reasons. No update, delete, automatic purge
or destructive migration is provided. Database backups include journal tables
and sources; retained-owner-database migration still needs its existing backup
gate. Migration 0012 was exercised only on a disposable database.

The local research API is `/api/research/decision-journal`: POST saves, GET lists
(default 20/max 100), GET `/requests/{request_id}` recovers an uncertain save,
and GET `/{entry_id}?schema_version=1&content_sha256=...` reads an exact entry.
Writes require configured allowed Origin and bounded JSON (16 KiB). The research
records page offers an explicit action/save and read-only history; safe text
notes remain unverified claims. No manual result/cost schema is introduced.

C-107 schema 2 `SnapshotDecisionJournalEntry` (ADR-0031 amendment 1, E2c2)
links the same kind of declaration to the exact persisted, quality-VALID
C-002v1 snapshot and C-003v1 report the owner is viewing. The server resolves
instrument, timeframe, `as_of`, last candle open time, candle count and
`fresh_until`, and rejects unknown, superseded, mismatched or stale snapshots.
POST the same endpoint with `snapshot_id`/`quality_report_id` instead of
`source`; read with `schema_version=2`. Migration 0014 widens the request index
to versions 1 and 2. Identity, authority flags and correction rules match v1.

C-107 schema 3 `FuturesDecisionJournalEntry` (ADR-0031 amendment 2, #673,
`owner-answer:futures-decisions` on #516) records a declaration on the
validated Futures research data the owner is viewing, with its direction.
- **What it embeds:** a server-resolved `FuturesObservation` (no new
  contract). That is the symbol, interval, served window (first open, last
  close, candle count) and, per file (klines, premium, funding, and mark when
  fetched), its sha256, `fetched_at`, first and last time and row count. Digests
  only, never a copy of the files. Live candles drawn after the research data
  are never recorded.
- **Direction:** `EXTERNAL_TRADE_INTENT` carries `direction` LONG or SHORT;
  `ABSTAIN` carries none.
- **Refusals:** the server re-validates the files as the Futures API does and
  refuses when a file changed since the owner viewed it
  (`JOURNAL_FUTURES_DATA_CHANGED`), or when the last research candle closed
  more than 26 hours before recording (`JOURNAL_FUTURES_DATA_STALE`; accepted
  at exactly 26 hours). Spot stays C-107v2 and long only: a Spot request with
  `direction: SHORT` is refused (`JOURNAL_SPOT_SHORT_REFUSED`), and `LONG` adds
  nothing to the stored entry.
- **API and storage:** POST the same endpoint with `market: "usdm"`, `symbol`,
  `interval`, `limit` and `viewed_files`; read with `schema_version=3`.
  Migration 0022 widens the request index to versions 1 to 3 (additive). The
  record profile is `PERSONAL_RESEARCH`. Identity, authority flags and
  correction rules match v1/v2; v1 and v2 entries are unchanged.

## C-108 — Owner-reported Spot trade outcome (#157, ADR-0032 queue E2)

C-108 schema 1 `OwnerTradeOutcome` records what the owner says happened after
an exact C-107v1 `EXTERNAL_TRADE_INTENT` entry: ordered fills (side, quantity,
USDT price, execution time) and, per fill, a fee in USDT with its source —
`STATEMENT` (copied from the exchange statement), `ESTIMATE` (e.g. a BNB or
base-asset fee converted by the owner) or `UNKNOWN` (no amount). Instrument is
taken from the journal entry's C-006v5 Spot context, never from the request.

The platform derives, with exact `Decimal` arithmetic: position status
(`CLOSED`/`OPEN`; long-only, sells can never exceed bought quantity), gross
result, total fees, net result and its basis (`STATEMENT_FEES`,
`INCLUDES_ESTIMATED_FEES`, or `UNAVAILABLE` with `POSITION_OPEN` /
`FEE_UNKNOWN`). `decision_recorded_before_first_fill` states whether the linked
decision was recorded prospectively. Facts are owner-reported:
`trade_facts_verified`, approval and execution flags are fixed false. This is
not C-044 TradeOutcome (execution-path outcome) and grants no learning,
qualification or trading authority.

Identity is UUIDv5 of the owner's request ID, so an identical retry returns the
original and changed content under that key conflicts (409); the content digest
covers every fact. Corrections append a new record with the exact C-108 parent
and a reason. Records live in the existing immutable lineage store (migration
0013 only extends its contract allowlist and adds a time index).

API (local research mode only): `/api/research/owner-outcomes` — POST saves
(allowed Origin, JSON ≤ 64 KiB, amounts as decimal strings), GET lists
(default 20/max 100), GET `/requests/{request_id}` recovers an uncertain save,
GET `/{outcome_id}?schema_version=1&content_sha256=...` reads an exact record.
The UI for this is queue item U8.

## C-109 — Owner-imported protocol v2 study verdict (E2f2, #558)

C-109 schema 1 `StudyVerdictRecord` stores the historical-stage verdict of one
pre-registered protocol v2 study (`spot-walk-forward-prospective` v2) that the
owner ran on his machine and imported (owner decision on #516: import the
report). It keeps the SHA-256 of the exact report bytes, the report's creation
time, strategy id/version/digest, protocol id/version/digest, the verdict
(`HISTORICAL_PASS` / `FAIL` / `INCONCLUSIVE`) and reasons, the development-era
portfolio max drawdown, and each dataset's symbol, timeframe and digest.

The import fails closed unless the report is a HISTORICAL-stage walk-forward
study of a registered candidate (`trend-daily-regime` v1 on 1d,
`range-reversion-4h` v1 on 4h) whose strategy and protocol digests equal the
current frozen definitions. Identity is UUIDv5 of the report digest, so an
identical re-import returns the stored record. Records are append-only in the
existing lineage store (migration 0015 only extends its contract allowlist).
Qualification, approval and execution flags are fixed false.

API (local research mode only): `/api/research/forward` — POST `/verdicts`
imports a report (allowed Origin, JSON ≤ 4 MiB), GET `/verdicts` lists them, GET
`/{strategy_id}?version=1` returns the SIMULATED forward record and stage
status derived from the latest matching verdict and the persisted snapshots.
CLI: `python -m trading_platform_api.research record-verdict <report.json>`.

**C-109 schema 2 — `ProtocolStudyVerdictRecord` (RV1, #621):** the verdict of
an owner-imported, pre-registered study that is not a protocol v2 walk-forward
study (`claude-correction:rv1-study-verdict-import` on #516).

- **Accepted reports:** `FUTURES_CARRY` (`funding-carry-8h` v1 under
  `futures-carry-holdout` v1), `GOLD_STUDY` (`gold-study` v1, candidates G1–G3)
  `SPOT_CANDIDATE_TOURNAMENT` (`spot-candidate-tournament` v1, C1–C9; FW1, #638)
  and `SPOT_TREND_HOLDOUT` (`ema-trend-atr-stop` v1 under `spot-trend-holdout`
  v1; FW1 item 8). For the last, both frozen digests are pinned
  (protocol `4ab04210…bac5`, strategy `53425349…e9a`, recomputed by the operator
  at `f29ca2d`). The report records no code commit, so the candidate's reasons
  end with `code_commit: not recorded in report`, and the API serves
  `code_commit: null` with that note. No commit is inferred.
- **Stored fields:**
  - the SHA-256 of the exact report bytes;
  - the report kind and creation time (null for carry, which records none);
  - the carry report's own `report_sha256`;
  - protocol id, version and digest;
  - one candidate verdict per candidate: strategy id, version and digest, status
    and reasons;
  - every bound data file: set, symbol, dataset and digest.
- **Statuses:** each kind has its own closed set: carry `PASS` / `FAIL` /
  `INCONCLUSIVE` / `UNAVAILABLE`; gold `GOLD_HIST_PASS` / `FAIL` / `INCONCLUSIVE`;
  tournament: one entry per candidate (`TOURNAMENT_PASS` / `PROVISIONAL_PASS` /
  `FAIL` / `INCONCLUSIVE`, with each set's hurdle result in its reasons) plus one
  `C<n>-S5` gold-check entry (`GOLD_PASS` / `GOLD_FAIL` / `GOLD_INCONCLUSIVE` /
  `UNAVAILABLE`); spot-trend-holdout `PASS` / `FAIL` / `INCONCLUSIVE`.
- **Import checks:** the import fails closed unless every digest equals the
  current frozen definition (carry also its self digest, gold every candidate
  exactly once).
- **Identity and storage:** identity is UUIDv5 of the report digest, under a
  namespace separate from schema 1. Schema 2 is listed separately, so schema 1
  consumers, including the forward stage, are unchanged. No migration: the
  lineage allowlist already holds C-109.
- **Tournament check:** the full frozen v1 protocol description and digest, and
  each of C1–C9's full frozen rule description and digest, exactly once.
- **Served scope (FW1 item 6):** the verdicts API adds `timeframe`, `instruments`
  and `instruments_by_set`, derived from the stored judged sets. Carry is `1h` with its
  development/holdout/unseen symbols, never the margin binding's `ALL`. These
  are not stored fields and not part of the record digest.
- **Authority:** qualification, approval and execution flags are fixed false.

**C-109 schema 3 — `VerdictHurdlesRecord` (FW1 item 3, #638):** the hurdle rows
an imported study report states, attached to the schema 1 or 2 verdict of the
same report bytes (owner decision on #638: "C-109 schema 3 + re-import").

- **Stored fields:** the report SHA-256; the linked verdict's schema (`1` or
  `2`) and `verdict_id` (checked to be that schema's UUIDv5 of the same
  digest); 1–400 rows of candidate id, set, hurdle name, value (decimal text or
  null), comparator (`>`, `>=`, `<=`), threshold (decimal text or null) and
  `met` (true, false or null); recorded time.
- **Taken from the report, never recomputed:** values from the report's
  evidence sections; thresholds from its protocol block, or the rule's fixed
  constant where the protocol has no field (`0` for "> 0" checks, carry's `3`
  positive windows), or the report's buy-and-hold / naive-carry figure for the
  risk-adjusted comparison; `met` from whether that hurdle's failure code is
  absent from the report's reasons for that set. Missing figures are null; `met`
  is null when the report did not evaluate or does not attribute the hurdle.
- **Hurdles per kind:**
  - protocol v2 (`development_era`): `MIN_TRADES`, `EXPECTANCY_AFTER_COSTS`,
    `BEATS_CASH`, `PORTFOLIO_MAX_DRAWDOWN`, `SYMBOL_MAX_DRAWDOWN <symbol>`,
    `RETURN_TO_DRAWDOWN_VS_BUY_AND_HOLD`, `POSITIVE_WINDOWS`, `PROFIT_FACTOR`,
    `BOOTSTRAP_LOWER_BOUND`;
  - carry (`development` / `holdout` / `unseen`): `MIN_EPISODES`,
    `MIN_DAYS_IN_POSITION` (development), `NET_RETURN`, `MAX_DRAWDOWN`,
    `RETURN_TO_DRAWDOWN_VS_NAIVE_CARRY`, `BOOTSTRAP_LOWER_BOUND` and
    `POSITIVE_WINDOWS` (development); unseen has `NET_RETURN` only;
  - gold (`GU`, `GD`): GU `MIN_TRADES`, `EXPECTANCY_AFTER_COSTS`,
    `RETURN_TO_DRAWDOWN_VS_PAXG_BUY_AND_HOLD`, `BONFERRONI_BOOTSTRAP_LOWER_BOUND`,
    `MAX_DRAWDOWN`; GD `EXPECTANCY_AFTER_COSTS`, `MAX_DRAWDOWN`;
  - tournament: S1 (H1) `MIN_TRADES`, `EXPECTANCY_AFTER_COSTS`,
    `RETURN_TO_DRAWDOWN_VS_BUY_AND_HOLD`, `POSITIVE_WINDOWS`,
    `PORTFOLIO_MAX_DRAWDOWN`, `SYMBOL_MAX_DRAWDOWN <symbol>`; S2 (H2) the first
    three plus `BONFERRONI_BOOTSTRAP_LOWER_BOUND`, `PORTFOLIO_MAX_DRAWDOWN`; S3
    (H3) and `C<n>-S5` gold the first three.
- **Import:** keyed by the report SHA-256 and idempotent. A new report stores
  its verdict and hurdles in one transaction. A re-import of the same bytes keeps
  the existing verdict and attaches the hurdles once; later re-imports append
  nothing. A different report for a study (protocol id and version) and
  candidate that already has a verdict is refused with 422
  `FORWARD_REPORT_DIFFERENT_FILE_FOR_SAME_STUDY`, naming the stored SHA-256.
  Imports are serialised by one advisory lock.
- **Served:** every verdict in `GET /verdicts` (`items` and
  `protocol_verdicts`) carries `hurdles` (rows) or, without a schema 3 record,
  `hurdles: null` and `hurdles_unavailable: "Unavailable: re-import for hurdles"`.
- **Identity and storage:** UUIDv5 of `"C-109:3:" + report SHA-256` under its
  own namespace; append-only; no migration (the allowlist already holds C-109).
  Qualification, approval and execution flags are fixed false.

## C-110 — Signal-engine record (SE1, #578)

C-110 schema 1 `SignalRecord` is one signal-engine evaluation of one strategy
version on one closed candle (owner direction 2026-12-04, #516
`owner-answer:order-flow-desk`). It is written by the engine runner (SE2) and
read by the signals API and the desk UI (SE3, UF3). Fields: strategy
id/version/SHA-256; market (`spot` | `usdm`); symbol; timeframe (`1h`, `4h`,
`8h`, `1d`); candle close time; side (`BUY` / `SELL` / `EXIT` / `NO_TRADE`);
validation stage (`NOT_VALIDATED` / `HISTORICAL_PASS` / `FORWARD_TESTING` /
`FORWARD_PASS` / `FAIL`, from the C-109 verdicts and the forward tracker);
data quality status and freshness; UPPER_SNAKE_CASE reason codes; evidence
(snapshot id, dataset SHA-256, indicator values); SIMULATED entry, stop,
target and size fraction under fixed fee and slippage bps; created time.

`actionable` is derived and true ONLY when the stage is `FORWARD_PASS`, the
data is `VALID` and fresh, and the side is not `NO_TRADE`. Every other record
is research / NO_TRADE evidence and needs at least one reason code. Data that
is not `VALID` can only give `NO_TRADE`; `NO_TRADE` and `EXIT` carry no entry
levels; `SELL` opens a simulated short and is allowed on `usdm` only (a Spot
long closes with `EXIT`; SE2 review, #516 `claude-correction:se2-from-se1-review`);
a record cannot be created before its candle closes. All money and
price values are `Decimal`.

Identity is UUIDv5 of (strategy id, version, market, symbol, timeframe, candle
close). Records are append-only in the existing lineage store (migration 0016
only extends its contract allowlist): the first evaluation of a candle wins, a
repeat returns it, and a repeat with a different strategy digest, side or
dataset SHA-256 fails closed (`SignalConflictError`, reported by the SE2 runner
as `CONFLICT`). Qualification, approval and execution flags
are fixed false; there is no order path.

## C-111 — Signal outcome (LM1a, #650)

C-111 schema 1 `SignalOutcomeRecord` is the prospective outcome of one C-110
signal (`claude-correction:learning-module` on #516, design fixed in
`owner-answer:lm1-design`). The outcome job (`POST
/api/research/signal-outcomes/run`, called by the daily check after the
signal-engine run) appends it once the candles that decide it have closed.
`GET /api/research/signal-outcomes` (filters: strategy, symbol, timeframe) and
`GET /api/research/signal-outcomes/{signal_id}` read it. LM1b's scoreboard
and the LM2 Learning view consume it.

- **Kinds:** `TRADE` for a `BUY` signal and `HORIZON` for `NO_TRADE` / `EXIT`.
  The side decides the kind. `SELL` is not produced by the engine yet and is
  refused.
- **TRADE:**
  - entry at the next open;
  - exit by replaying the frozen strategy on the validated candles (`SIGNAL_EXIT`, `TIME_EXIT` or `STOP`);
  - gross return, funding return (USD-M only: each settlement after the entry open up to and including the exit open, on the position's units at the mark), and net return after the signal record's own fee and slippage bps;
  - bars held.
  
  A replay that has no entry at the signal candle, or a changed strategy digest, is unresolvable and nothing is appended.
- **HORIZON:** close-to-close returns after 1, 5 and 20 bars from the signal close. No costs, because nothing was traded.
- **Both kinds:**
  - maximum adverse (≤ 0) and favourable (≥ 0) excursion;
  - regime tag: BTC `ABOVE_200D` / `BELOW_200D` against its 200-day simple average on the last daily candle closed by the signal, and the volatility tercile `LOW` / `MID` / `HIGH` (the instrument's 20-day realised volatility of daily closes ranked against its own trailing 365 days). Either is `UNAVAILABLE` when there is not enough history.
- **Digests:**
  - the signal's `content_sha256`;
  - the SHA-256 of exactly the candles used, from the first candle to the last deciding candle, with that range;
  - the SHA-256 of the daily candles used for the regime.
- **Identity and storage:**
  - The record id is the signal id: one outcome per signal.
  - Append-only in the lineage store; migration 0020 only extends the contract allowlist.
  - The first stored outcome wins, and a later computation never replaces it.
  - A signal whose candles have not closed stays pending and is tried on the next run.
  - **Older history:** a signal older than the latest snapshot window is computed on history stitched from the persisted snapshots, as the forward trackers do. A BUY gets the engine's 501-candle window; every signal gets 386 days of daily history for the regime tag. When older snapshots don't cover it, the signal stays pending and is never guessed.
- **Labels and authority:** every record carries `evidence_label` `RESEARCH_NOT_PROVEN`. A C-111 outcome never makes a signal actionable; only a pre-registered forward pass does. Qualification, approval and execution flags are fixed false. All money and return values are `Decimal`.

## C-112 — Decision–signal link (LM1c, #650)

C-112 schema 1 `DecisionSignalLink` records that one owner decision (C-107 schema 1, 2 or 3) considered one engine signal (C-110). For a C-107v3 trade intent (#673) the link's `declared_action` names the direction (`EXTERNAL_TRADE_INTENT_LONG` or `_SHORT`). It is classified as follows: SHORT on SELL and LONG on BUY are FOLLOWED; LONG on SELL, SHORT on BUY, and either on NO_TRADE/EXIT are ACTED_AGAINST. A v3 decision links only to a signal on its own market, symbol and interval (`SIGNAL_SCOPE_MISMATCH` otherwise). `DIRECTION_NOT_RECORDED` remains only for undirected (v1/v2) entries. Existing links are unchanged. It follows `owner-answer:LM1c` on #516: a separate append-only record, so journal entries and their digests are never changed.
- **Endpoints:** `POST /api/research/decision-journal/{entry_id}/signal-links` (`{"signal_id": …}`, exact Origin) appends a link. `GET` on the same path lists the decision's current links. The LM1b scoreboard consumes them.
- **What the server checks:** it reads both records and refuses a signal created after the decision was recorded (`SIGNAL_AFTER_DECISION`; no hindsight links). It stores the decision's declared action, the signal's side and both timestamps next to the two digest-bound references.
- **Classification** (owner's table; C-107 records no direction):

  | Signal side | ABSTAIN | EXTERNAL_TRADE_INTENT |
  |---|---|---|
  | BUY | SKIPPED | FOLLOWED |
  | NO_TRADE / EXIT | FOLLOWED | ACTED_AGAINST |
  | SELL (Futures short) | SKIPPED | DIRECTION_NOT_RECORDED (counted, never compared) |

- **Identity and corrections:** the link id derives from the content digest. A repeat of the same decision and signal returns the stored link. A correction is a new link naming the link it supersedes (`supersedes_link_id` and `correction_reason`). Only a current link may be superseded (`SIGNAL_LINK_NOT_CURRENT`). A plain retry for a signal that was corrected away is refused (`SIGNAL_LINK_SUPERSEDED`), so a decision is never counted twice. Migration 0021 only extends the contract allowlist.
- **Labels and authority:** `evidence_label` `RESEARCH_NOT_PROVEN`; qualification, approval and execution flags are fixed false. A link never makes a signal actionable.
