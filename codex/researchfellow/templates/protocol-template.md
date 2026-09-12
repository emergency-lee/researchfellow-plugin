# Study Protocol v{{version}}

**Project:** {{project_name}}
**Date:** {{date}}
**Status:** Draft

---

## 1. Background and Rationale

{{background}}

### 1.1 Knowledge Gap

{{knowledge_gap}}

## 2. Objectives

### 2.1 Primary Objective
{{primary_objective}}

{{question_class_clinical_decision_target_population_estimand}}

### 2.2 Secondary Objectives
{{secondary_objectives}}

## 3. Methods

### 3.1 Study Design
{{study_design}}

### 3.2 Data Source
{{data_source}}

{{coverage_sampling_linkage_observability_limitations}}

### 3.3 Study Population

{{care_domain_calendar_entry_bounds_source_coverage_age_reference_date}}

{{first_admission_lookback_washout_transfer_reentry_selection_algorithm}}

#### Inclusion Criteria
{{inclusion_criteria}}

#### Exclusion Criteria
{{exclusion_criteria}}

### 3.4 Exposure Definition
{{exposure_definition}}

{{comparator_indication_new_or_prevalent_use_strategy_alignment}}

{{treatment_identity_codes_route_dose_indication_administration_vs_order}}

{{initiation_timestamp_window_boundaries_preadmission_delayed_start_death_before_start}}

{{discontinuation_switch_crossover_cointervention_and_person_time_assignment}}

### 3.5 Outcome Definition

#### Primary Outcome
{{primary_outcome}}

{{ascertainment_algorithm_validation_horizon_competing_events}}

{{event_source_reference_date_boundary_out_of_hospital_linkage_coverage_lag_failures}}

#### Secondary Outcomes
{{secondary_outcomes}}

### 3.6 Covariates
{{covariates}}

{{causal_roles_baseline_measurement_windows_units_missing_codes}}

{{desired_vs_available_adjustment_set_causal_clinical_basis_and_omitted_confounders}}

### 3.7 Index Date and Follow-up
- **Index date:** {{index_date}}
- **Follow-up start:** {{followup_start}}
- **Follow-up end:** {{followup_end}}
- **Minimum follow-up:** {{min_followup}}

{{eligibility_assignment_followup_alignment_censoring_reentry_rationale}}

Do not require survival to a future minimum follow-up merely to enter a baseline cohort;
explain delayed entry, landmark conditioning or other selection when scientifically intended.

### 3.8 Sample Size Considerations
{{sample_size}}

{{group_n_events_nonevents_parameter_df_clusters_ess_precision_known_or_assumed}}

## 4. Statistical Analysis Plan (Summary)

See full SAP document for details.

- **Primary analysis:** {{primary_analysis}}
- **Key sensitivity analyses:** {{sensitivity_analyses}}

## 5. Potential Biases and Limitations
{{biases_limitations}}

{{threat_mechanism_mitigation_residual_consequence_and_alternative_design}}

{{knowledge_assessment_ref_and_reassessment_triggers}}

For a synthetic rehearsal only: {{generator_version_seed_assignment_outcome_rules_and_parameters}}

Separate hypothetical clinical definitions from the generator's actual behavior; do not
invent treatment identities, observation sources or causal mechanisms. Apply
`references/operational-definitions.md` before calling the definitions complete.

## 6. Ethical Considerations
{{ethics}}

## 7. Timeline
{{timeline}}

---

*Confirm the protocol under ResearchFellow's existing gate contract. Record any subsequent
change, its timing and affected analyses; this template does not establish executable support.*
