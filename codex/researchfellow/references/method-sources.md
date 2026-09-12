# Methodological and reporting source map

These are foundational references and official entry points, not a systematic review or
a claim that every method/combination has been externally validated. The decision cards
are a ResearchFellow synthesis, not verbatim guideline requirements. Reporting sources
were consulted in the 2026-09-11 capability audit; methodological references below provide
traceable foundations. For a selected advanced method, read the relevant original passage
and the **installed version's** package documentation before finalizing implementation.
Record source/version/access date with the decision; do not repeatedly fetch unchanged
sources or pretend a live manual is an immutable numerical-validation artifact.

## Foundations tied to decisions

| Decision area | Source | What it supports / does not prove |
|---|---|---|
| Identification, time-varying treatment, standardization/IPW/g-estimation | Hernán MA, Robins JM. *Causal Inference: What If* (2020), [author book site](https://www.hsph.harvard.edu/miguel-hernan/causal-inference-book/) | Identification versus estimation, longitudinal g-methods; not validation of our code |
| Target-trial emulation | Hernán & Robins (2016), [doi:10.1093/aje/kwv254](https://doi.org/10.1093/aje/kwv254) | Explicit trial protocol and emulation; label alone does not remove bias |
| Modified Poisson for binary RR | Zou (2004), [doi:10.1093/aje/kwh090](https://doi.org/10.1093/aje/kwh090) | Robust-variance RR estimation; not generic support for all clustered/weighted combinations |
| EPV is not a universal adequacy threshold | van Smeden et al. (2016), [doi:10.1186/s12874-016-0267-3](https://doi.org/10.1186/s12874-016-0267-3) | Context-dependent information assessment, not “few events are harmless” |
| Prediction sample size | Riley et al. (2020), [doi:10.1136/bmj.m441](https://doi.org/10.1136/bmj.m441) | Outcome/parameter/performance-dependent planning; not a fixed EPV rule |
| Overlap/balancing weights | Li, Morgan & Zaslavsky (2018), [doi:10.1080/01621459.2016.1260466](https://doi.org/10.1080/01621459.2016.1260466) | Weighting targets and balance; overlap effect is not automatically ATE |
| Competing risks | Austin, Lee & Fine (2016), [doi:10.1161/CIRCULATIONAHA.115.017719](https://doi.org/10.1161/CIRCULATIONAHA.115.017719) | CIF versus hazards and competing-risk analysis distinctions |
| MI implementation | White, Royston & Wood (2011), [doi:10.1002/sim.4067](https://doi.org/10.1002/sim.4067) | MICE model construction and practical checks, not automatic MAR validity |
| Missing-data reporting/pitfalls | Sterne et al. (2009), [doi:10.1136/bmj.b2393](https://doi.org/10.1136/bmj.b2393) | Missingness assumptions, imputation practice and transparent reporting |
| Staggered DiD | Callaway & Sant'Anna (2021), [doi:10.1016/j.jeconom.2020.12.001](https://doi.org/10.1016/j.jeconom.2020.12.001) | Group-time treatment-effect targets under identification assumptions |

## Official reporting guidance

- [STROBE](https://www.strobe-statement.org/checklists/): use the design-specific cohort,
  case-control or cross-sectional checklist. It is reporting guidance, not a quality score.
- [RECORD](https://www.record-statement.org/checklist.php): extension for routinely collected
  health data. Official item numbering is **not** the local R1–R8 shorthand.
- [SAMPL](https://www.equator-network.org/wp-content/uploads/2013/07/SAMPL-Guidelines-6-27-13.pdf):
  statistical methods and analysis reporting. Apply alongside the design checklist.
- [TRIPOD+AI](https://www.tripod-statement.org/tripod-ai/): prediction reporting for regression
  and machine learning; replaces the 2015 checklist. Local JSON remains a legacy subset.
- [ICMJE manuscript preparation](https://www.icmje.org/recommendations/browse/manuscript-preparation/preparing-for-submission.html):
  authorship/disclosure/manuscript framework and target-journal requirements.
- [EQUATOR library](https://www.equator-network.org/): locate current STARD, CONSORT/SPIRIT,
  PRISMA and CHEERS documents/extensions for specialty routes. Do not claim those workflows
  are fully implemented because this source map names them.
- [ICH efficacy guidelines](https://www.ich.org/page/efficacy-guidelines): E9/E9(R1) for trial
  statistical principles, estimands and sensitivity, when a trial is in scope.

## Implementation documentation: select, don't load all

- Outcome/time-to-event: [survival](https://cran.r-project.org/package=survival),
  [flexsurv](https://cran.r-project.org/package=flexsurv),
  [cmprsk](https://cran.r-project.org/package=cmprsk),
  [mstate](https://cran.r-project.org/package=mstate),
  [JMbayes2](https://cran.r-project.org/package=JMbayes2).
- Dependence/weights: [geepack](https://cran.r-project.org/package=geepack),
  [lme4](https://cran.r-project.org/package=lme4),
  [survey](https://cran.r-project.org/package=survey),
  [clubSandwich](https://cran.r-project.org/package=clubSandwich).
- Causal estimators: [WeightIt](https://ngreifer.github.io/WeightIt/),
  [cobalt](https://ngreifer.github.io/cobalt/),
  [MatchIt](https://kosukeimai.github.io/MatchIt/),
  [marginaleffects](https://marginaleffects.com/),
  [tmle](https://cran.r-project.org/package=tmle),
  [did](https://bcallaway11.github.io/did/).
- Missingness/sparse data: [mice](https://amices.org/mice/),
  [brglm2](https://cran.r-project.org/package=brglm2),
  [Stan diagnostics](https://mc-stan.org/docs/).
- Prediction/diagnosis: [rms](https://cran.r-project.org/package=rms),
  [glmnet](https://glmnet.stanford.edu/),
  [pmsampsize](https://cran.r-project.org/package=pmsampsize),
  [pROC](https://cran.r-project.org/package=pROC).

These packages are candidates, **not dependencies asserted to be installed**, and their
names are not accepted runner enums. Check licensing, API/version, data structures,
supported weighting/missingness/variance combinations and actual numerical behavior.
