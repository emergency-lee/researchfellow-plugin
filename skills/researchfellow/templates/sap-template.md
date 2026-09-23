# Statistical Analysis Plan v{{version}}

**Project:** {{project_name}}
**Protocol version:** {{protocol_version}}
**Date:** {{date}}
**Status:** Draft

Authoring contract: use the selected knowledge/method packs. Unknown fields stay unknown;
remove non-applicable prompts with a reason. This is a scientific specification, not proof
that the current runner implements every selected option.

---

## 1. Study Design Summary
{{design_summary}}

## 2. Analysis Populations
{{analysis_populations}}

### 2.1 Estimand and observation timeline
{{population_strategies_comparator_outcome_horizon_contrast}}

{{time_zero_baseline_windows_censoring_competing_events}}

### 2.2 Information profile and feasibility
{{rows_independent_persons_group_n_events_nonevents_clusters_followup}}

{{candidate_parameter_df_overlap_weights_ess_missingness_measurement}}

Distinguish observed aggregates, assumptions, hypothetical scenarios and unknowns.
Link the versioned knowledge assessment and input evidence: {{knowledge_assessment_ref}}

## 3. Primary Analysis

### 3.1 Primary Outcome
{{primary_outcome}}

### 3.2 Statistical Model
{{primary_model}}

{{formula_family_link_functional_forms_reference_categories}}

{{study_specific_recommendation_alternative_unsuitable_conditions}}

<!-- Screen presentation required: the recommendation, the alternatives and the
     unsuitable conditions above go into the confirmation question itself as the
     candidate table in references/interaction-model.md. The researcher chooses from that
     table; this file is the record, not the only place the evidence lives. -->

### 3.3 Covariates for Adjustment
{{covariates}}

{{causal_roles_timing_selection_rationale_not_table1_pvalues}}

{{scientifically_desired_set_vs_measured_set_indication_severity_omitted_common_causes}}

Availability and prespecification alone do not justify sufficient adjustment. Explain
why a restricted set (including age-only) supports the intended claim or limits it to
a partially adjusted association. Reconcile with `references/operational-definitions.md`.

### 3.4 Effect Measure
{{effect_measure}}

{{marginal_or_conditional_target_standardization_population}}

{{matching_weighting_sampling_dependence_variance_ci_method}}

### 3.5 Handling of Missing Data
{{missing_data}}

{{mechanism_assumptions_imputation_structure_pooling_diagnostics_mnar_sensitivity}}

## 4. Secondary Analyses

### 4.1 Secondary Outcomes
{{secondary_analyses}}

## 5. Sensitivity Analyses (Pre-specified)

| # | Threat / alternative assumption | Method and target retained or changed | Output and implication | Label |
|---|---|---|---|---|
{{sensitivity_table}}

## 6. Subgroup Analyses (Pre-specified)

| # | Modifier / clinical rationale | Interaction scale and contrast | Cell information / uncertainty | Label |
|---|---|---|---|---|
{{subgroup_table}}

## 7. Exploratory Analyses

*Any analysis not listed above will be labeled as exploratory in the manuscript.*

{{exploratory_analyses}}

## 8. Multiple Comparisons
{{multiple_comparisons}}

{{inferential_families_hierarchy_error_control_or_justification}}

## 9. Model Diagnostics

| Assumption / risk | Diagnostic and evidence | Failure condition | Prespecified response / changed target |
|---|---|---|---|
{{method_specific_diagnostics_and_fallbacks}}

Select checks for the actual method: residual structure/influence, separation, support and
balance/ESS, PH, competing events, cluster information, MI/weighting, or prediction calibration.
Do not treat a list of diagnostic names as evidence of successful checks.

## 10. Sample Size and Precision

효과 가정은 출처와 성격을 밝힌다. 문헌 효과, 임상적으로 중요한 차이, 파일럿 추정,
가상 시나리오를 구분한다. 근거 없는 전형적 값을 발명하지 않는다.

### 10.1 Effect/precision assumptions and provenance
{{effect_size_source}}

### 10.2 A priori calculation (when still possible)

Approach: closed-form / simulation

{{sample_size_approach}}

### 10.3 Already-collected retrospective data

post-hoc power 대신 precision과 confidence interval을 우선한다.

{{precision_plan}}

## 11. Tables and Figures Plan

| # | Type / target | Population / denominator / horizon | Effect / CI / units / diagnostic | Source binding / status |
|---|---|---|---|---|
{{tables_figures}}

## 12. Software and Packages
{{software}}

### 12.1 Executable support and validation
{{validated_draft_or_unsupported_exact_configuration}}

{{reference_cases_failure_cases_variance_validation_package_versions}}

### 12.2 Run-to-result contract
{{data_sap_script_config_versions_seeds_run_logs_output_cells}}

## 13. Decision timing and amendments

{{outcome_information_visible_at_choice_confirmation_date_decision_ids}}

{{amendment_trigger_reason_prespecified_vs_posthoc_dependency_invalidation}}

---

*SAP는 결과를 보기 전에 추정 목표와 방법을 기록한다. 결과를 본 뒤의 변경을 막지는 않는다 — 사전 지정과 사후 변경을 구분해 기록하며, 추가분은 exploratory로 표시한다.*
