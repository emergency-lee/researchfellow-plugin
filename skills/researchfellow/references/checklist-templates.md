# Reporting Checklist Templates

> **Machine screen definitions:** `references/checklists/{strobe,record,tripod}.json`.
> `scripts/checklist_map.py` consumes selected legacy items using keyword matching.
> These files are not the official full checklists, and a hit is not verified coverage.
> This companion retains their identifiers for compatibility and explains the limits.
> Read [reporting-and-interpretation.md](reporting-and-interpretation.md) for substantive
> review, and [method-sources.md](method-sources.md) for official guidance.

## STROBE Checklist (Observational Studies)

Use for cohort, case-control, and cross-sectional studies.

| # | Item | Section | Description |
|---|------|---------|-------------|
| 1a | Title | Title | Study design in title |
| 1b | Abstract | Abstract | Structured summary (background, methods, results, conclusions) |
| 2 | Background | Introduction | Scientific background and rationale |
| 3 | Objectives | Introduction | Specific objectives, including pre-specified hypotheses |
| 4 | Study design | Methods | Key elements of study design early in paper |
| 5 | Setting | Methods | Setting, locations, relevant dates (enrollment, exposure, follow-up, data collection) |
| 6a | Participants | Methods | Eligibility criteria, sources/methods of selection |
| 6b | Participants | Methods | For matched studies: matching criteria and number of matched per case |
| 7 | Variables | Methods | All outcomes, exposures, predictors, confounders, effect modifiers clearly defined |
| 8 | Data sources | Methods | Sources of data and details of assessment methods |
| 9 | Bias | Methods | Efforts to address potential bias |
| 10 | Study size | Methods | How study size was arrived at |
| 11 | Quantitative variables | Methods | How quantitative variables were handled, grouping choices |
| 12a | Statistical methods | Methods | All statistical methods including confounders |
| 12b | Statistical methods | Methods | Subgroups and interactions |
| 12c | Statistical methods | Methods | Missing data handling |
| 12d | Statistical methods | Methods | Loss to follow-up |
| 12e | Statistical methods | Methods | Sensitivity analyses |
| 13a | Participants | Results | Numbers at each stage (flow diagram) |
| 13b | Participants | Results | Reasons for non-participation |
| 13c | Participants | Results | Consider flow diagram |
| 14a | Descriptive data | Results | Characteristics of participants and exposures |
| 14b | Descriptive data | Results | Number with missing data per variable |
| 15 | Outcome data | Results | Number of outcome events or summary measures |
| 16a | Main results | Results | Unadjusted/adjusted estimates and precision; confounders and why included (not a universal requirement for p-values) |
| 16b | Main results | Results | Category boundaries for continuous variables |
| 16c | Main results | Results | Meaningful translations of relative measures |
| 17 | Other analyses | Results | Other analyses done (subgroup, interaction, sensitivity) |
| 18 | Key results | Discussion | Summary of key results with reference to objectives |
| 19 | Limitations | Discussion | Bias/imprecision, including direction and magnitude when defensible |
| 20 | Interpretation | Discussion | Cautious interpretation considering objectives, limitations, multiplicity |
| 21 | Generalizability | Discussion | Generalizability (external validity) |
| 22 | Funding | Other | Funding and role of funders |

## RECORD Checklist (Routinely Collected Data)

Extension of STROBE for studies using routinely collected health data (EHR, claims, registries).

Local R1–R8 shorthand below is **not official RECORD numbering** and is not complete.
Do not submit these labels as the official checklist. The approximate content crosswalk
is provided after this legacy table; inspect the actual official text at submission.

| # | Item | Section | Description |
|---|------|---------|-------------|
| R1 | Data source | Methods | Type of data (EHR, claims, registry) and purpose of collection |
| R2 | Data cleaning | Methods | Methods of data cleaning |
| R3 | Linkage | Methods | Record linkage methods, if applicable |
| R4 | Study period | Methods | Start and end dates of study period |
| R5 | Codes | Methods | Codes used to identify exposures, outcomes, covariates (e.g., ICD, ATC) |
| R6 | Code validation | Methods | Validation of codes used |
| R7 | Data access | Methods | Data access and cleaning methods (researchers vs analysts) |
| R8 | Sensitivity of codes | Results | Sensitivity analysis for code definitions |

### RECORD official crosswalk and missing obligations

| Local shorthand | Related official content (not necessarily one-to-one) |
|---|---|
| R1 | 1.1 routine-data type/name in title/abstract; detailed source description also needed |
| R2 | 12.2 data cleaning |
| R3 | 1.3 linkage identified; 6.3 population linkage/flow; 12.3 linkage methods/quality |
| R4 | 1.2 region/time in title/abstract, with STROBE 5 setting/dates |
| R5 | 6.1 population selection algorithms; 7.1 exposure/outcome/confounder/effect-modifier codes |
| R6 | 6.2 validation of population-selection codes/algorithms; variable measurement/validation also report under applicable STROBE/RECORD text |
| R7 | 12.1 researchers' access to database population; cleaning separately 12.2 |
| R8 | No standalone official “R8” item: relevant sensitivity under STROBE 12e/17; cohort filtering/availability under RECORD 13.1 when applicable |

Also inspect RECORD 19.1 (limitations of data not collected for this research question,
including misclassification, unmeasured confounding, missingness and changing eligibility)
and 22.1 (access to protocol, raw data and programming code). Do not promise access that
governance forbids; state actual restrictions. The local screen does not cover all of this.

## TRIPOD Checklist (Prediction Models)

**Legacy TRIPOD (2015) selected items**, retained for the current mapper. For actual
prediction/prognostic development or validation use **TRIPOD+AI** for regression and ML.
The table below is not a complete or current compliance claim. AUC alone does not satisfy
calibration; headings alone do not satisfy limitations or any other substantive item.

| # | Item | Section |
|---|------|---------|
| 1 | Title | Identify as development/validation of multivariable prediction model |
| 2 | Abstract | Structured abstract |
| 3a | Background | Medical context and rationale |
| 3b | Objectives | Study objectives |
| 4a | Source of data | Design (cohort, RCT, etc.) |
| 4b | Data collection | How and when |
| 5a | Participants | Eligibility |
| 5b | Treatment | Any treatments received |
| 6a | Outcome | Clearly define outcome |
| 6b | Assessment | Blind to predictors? |
| 7a | Predictors | All predictors clearly defined |
| 7b | Assessment | Blind to outcome? |
| 8 | Sample size | How determined |
| 9 | Missing data | Handling approach |
| 10a | Model | Specify type |
| 10b | Predictors | Selection method |
| 10d | Validation | Internal or external |
| 11 | Risk groups | How created |
| 12 | Development vs validation | Report separately |
| 13a | Flow | Participant flow diagram |
| 14a | Characteristics | Demographics and predictors |
| 15a | Model development | Show full model |
| 15b | Performance | Overall and subgroups |
| 16 | Performance | Discrimination and calibration |
| 17 | Implications | Clinical use |
| 18 | Limitations | Study limitations |
| 19a | Interpretation | Results in context |
| 20 | Supplementary | Model specification for calculation |
