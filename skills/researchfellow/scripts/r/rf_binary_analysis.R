#!/usr/bin/env Rscript
# ResearchFellow validated_core binary-outcome R engine.
# Config is JSON (parsed, never sourced). Identifiers re-checked before formulas.
# Candidate emission of this file is not scientific validation.

LOCAL_FAILED <- new.env(parent = emptyenv())

failed <- function(code, extra = NULL) {
  LOCAL_FAILED$code <- code
  if (!is.null(extra)) {
    LOCAL_FAILED$extra <- extra
  }
  stop(code, call. = FALSE)
}

is_valid_ident <- function(x) {
  is.character(x) && length(x) == 1 && grepl("^[A-Za-z][A-Za-z0-9_]{0,63}$", x, perl = TRUE)
}

as_chr <- function(x) {
  if (is.null(x) || length(x) == 0) {
    return(character(0))
  }
  as.character(unlist(x, use.names = FALSE))
}

scalar_chr <- function(x, default = NULL) {
  if (is.null(x) || length(x) == 0) {
    return(default)
  }
  as.character(x[[1]])
}

scalar_int <- function(x, default = NA_integer_) {
  if (is.null(x) || length(x) == 0) {
    return(as.integer(default))
  }
  as.integer(x[[1]])
}

scalar_lgl <- function(x, default = FALSE) {
  if (is.null(x) || length(x) == 0) {
    return(isTRUE(default))
  }
  isTRUE(x[[1]])
}

unbox_or_na <- function(x) {
  if (is.null(x) || length(x) == 0 || (is.atomic(x) && is.na(x))) {
    return(NA)
  }
  jsonlite::unbox(x)
}

finite_or_fail <- function(x, code = "nonfinite_estimate") {
  if (length(x) != 1 || !is.numeric(x) || !is.finite(x)) {
    failed(code)
  }
  as.numeric(x)
}

add_local_lib <- function() {
  args_all <- commandArgs(trailingOnly = FALSE)
  file_arg <- grep("^--file=", args_all, value = TRUE)
  if (length(file_arg) >= 1) {
    script <- sub("^--file=", "", file_arg[[1]])
    lib <- file.path(dirname(normalizePath(script, mustWork = FALSE)), "library")
    if (dir.exists(lib)) {
      .libPaths(c(lib, .libPaths()))
    }
  }
}

load_jsonlite <- function() {
  if (!requireNamespace("jsonlite", quietly = TRUE)) {
    failed("missing_r_package_jsonlite")
  }
}

read_config <- function(path) {
  cfg <- tryCatch(
    jsonlite::fromJSON(path, simplifyVector = FALSE),
    error = function(e) failed("config_parse_failed")
  )
  if (!is.list(cfg)) {
    failed("config_parse_failed")
  }
  cfg
}

read_data <- function(path) {
  dat <- tryCatch(
    utils::read.csv(path, stringsAsFactors = FALSE, check.names = FALSE, fileEncoding = "UTF-8"),
    error = function(e) failed("data_read_failed")
  )
  if (!is.data.frame(dat) || nrow(dat) < 2) {
    failed("insufficient_rows")
  }
  dat
}

require_ident <- function(x, code = "invalid_identifier") {
  if (!is_valid_ident(x)) {
    failed(code)
  }
  x
}

is_binary01 <- function(v) {
  x <- v[!is.na(v)]
  length(x) > 0 && all(x %in% c(0, 1))
}

is_numeric_cov <- function(v) {
  is.numeric(v) && !is.factor(v)
}

ess <- function(w) {
  if (length(w) == 0) {
    return(NA_real_)
  }
  sw <- sum(w)
  sw2 <- sum(w * w)
  if (!is.finite(sw) || !is.finite(sw2) || sw2 <= 0) {
    return(NA_real_)
  }
  (sw * sw) / sw2
}

ess_arm <- function(w, mask) {
  ess(w[mask])
}

hajek_risks <- function(y, a, w) {
  if (any(!is.finite(w))) {
    failed("nonfinite_weights")
  }
  den1 <- sum(w * a)
  den0 <- sum(w * (1 - a))
  if (!is.finite(den1) || !is.finite(den0) || den1 <= 0 || den0 <= 0) {
    failed("weight_denominator")
  }
  r1 <- sum(w * a * y) / den1
  r0 <- sum(w * (1 - a) * y) / den0
  list(r1 = finite_or_fail(r1), r0 = finite_or_fail(r0))
}

contrast <- function(r1, r0, measure) {
  if (identical(measure, "RD")) {
    return(finite_or_fail(r1 - r0))
  }
  if (identical(measure, "RR")) {
    if (r0 <= 0) {
      failed("nonfinite_rr_denominator")
    }
    return(finite_or_fail(r1 / r0))
  }
  failed("unsupported_measure")
}

make_formula <- function(lhs, rhs_terms) {
  require_ident(lhs)
  if (length(rhs_terms) == 0) {
    return(stats::as.formula(paste(lhs, "~ 1")))
  }
  for (nm in rhs_terms) {
    require_ident(nm)
  }
  stats::as.formula(paste(lhs, "~", paste(rhs_terms, collapse = " + ")))
}

warn_to_code <- function(msg) {
  if (grepl("fitted probabilities", msg, ignore.case = TRUE)) {
    return("separation")
  }
  if (grepl("converge", msg, ignore.case = TRUE)) {
    return("glm_not_converged")
  }
  if (grepl("singular|rank-deficient|not defined", msg, ignore.case = TRUE)) {
    return("singular_fit")
  }
  NULL
}

fit_glm_bin <- function(dat, lhs, rhs_terms) {
  fml <- make_formula(lhs, rhs_terms)
  warn_code <- NULL
  fit <- withCallingHandlers(
    tryCatch(
      stats::glm(fml, data = dat, family = stats::binomial(), model = FALSE),
      error = function(e) {
        msg <- conditionMessage(e)
        mapped <- warn_to_code(msg)
        if (!is.null(mapped)) {
          failed(mapped)
        }
        failed("model_fit_failed")
      }
    ),
    warning = function(w) {
      mapped <- warn_to_code(conditionMessage(w))
      if (!is.null(mapped)) {
        warn_code <<- mapped
      }
      invokeRestart("muffleWarning")
    }
  )
  if (!is.null(warn_code)) {
    failed(warn_code)
  }
  if (is.null(fit) || !isTRUE(fit$converged)) {
    failed("glm_not_converged")
  }
  cf <- stats::coef(fit)
  if (any(!is.finite(cf))) {
    failed("nonfinite_coef")
  }
  fit
}

fit_outcome <- function(dat, y, a, x) {
  fit_glm_bin(dat, y, c(a, x))
}

fit_ps <- function(dat, a, x) {
  rhs <- if (length(x) == 0) "1" else x
  if (identical(rhs, "1")) {
    return(fit_glm_bin(dat, a, character(0)))
  }
  fit_glm_bin(dat, a, x)
}

predict_a <- function(fit, dat, a, aval) {
  d2 <- dat
  d2[[a]] <- as.numeric(aval)
  p <- tryCatch(
    suppressWarnings(as.numeric(stats::predict(fit, newdata = d2, type = "response"))),
    error = function(e) failed("outcome_predict_failed")
  )
  if (length(p) != nrow(dat) || any(!is.finite(p))) {
    failed("outcome_predict_failed")
  }
  p
}

ps_scores <- function(fit, dat) {
  p <- tryCatch(
    suppressWarnings(as.numeric(stats::fitted(fit))),
    error = function(e) failed("ps_predict_failed")
  )
  if (length(p) != nrow(dat) || any(!is.finite(p))) {
    failed("ps_predict_failed")
  }
  p
}

positivity_guard <- function(ps) {
  ps_min <- min(ps)
  ps_max <- max(ps)
  warning_flag <- isTRUE(ps_min < 0.01 || ps_max > 0.99)
  if (ps_min <= 1e-12 || ps_max >= (1 - 1e-12)) {
    failed("positivity_violation")
  }
  list(ps_min = ps_min, ps_max = ps_max, positivity_warning = warning_flag)
}

iptw_weights <- function(a, ps, stabilized) {
  pA <- mean(a)
  if (isTRUE(stabilized)) {
    w <- ifelse(a == 1, pA / ps, (1 - pA) / (1 - ps))
  } else {
    w <- ifelse(a == 1, 1 / ps, 1 / (1 - ps))
  }
  if (any(!is.finite(w) | w < 0)) {
    failed("nonfinite_weights")
  }
  w
}

overlap_weights <- function(a, ps) {
  w <- ifelse(a == 1, 1 - ps, ps)
  if (any(!is.finite(w) | w < 0)) {
    failed("nonfinite_weights")
  }
  w
}

unweighted_pooled_sd <- function(x, a) {
  s1 <- stats::sd(x[a == 1])
  s0 <- stats::sd(x[a == 0])
  if (!is.finite(s1) || !is.finite(s0)) {
    return(NA_real_)
  }
  sqrt((s1 * s1 + s0 * s0) / 2)
}

weighted_mean <- function(x, w) {
  sw <- sum(w)
  if (!is.finite(sw) || sw <= 0) {
    return(NA_real_)
  }
  sum(w * x) / sw
}

balance_smd <- function(dat, a, x, w) {
  rule <- "smd_fixed_unweighted_pooled_sd"
  if (length(x) == 0) {
    return(list(
      evaluated = FALSE,
      warning = "balance_not_evaluated",
      rule = rule,
      covariates = list()
    ))
  }
  av <- dat[[a]]
  rows <- list()
  for (nm in x) {
    xv <- dat[[nm]]
    denom <- unweighted_pooled_sd(xv, av)
    m1 <- mean(xv[av == 1])
    m0 <- mean(xv[av == 0])
    smd_u <- if (is.finite(denom) && denom > 0) (m1 - m0) / denom else NA_real_
    mw1 <- weighted_mean(xv[av == 1], w[av == 1])
    mw0 <- weighted_mean(xv[av == 0], w[av == 0])
    smd_w <- if (is.finite(denom) && denom > 0 && is.finite(mw1) && is.finite(mw0)) (mw1 - mw0) / denom else NA_real_
    rows[[length(rows) + 1]] <- list(
      name = nm,
      smd_unweighted = smd_u,
      smd_weighted = smd_w,
      denominator_sd_unweighted = denom,
      mean_exposed_unweighted = m1,
      mean_unexposed_unweighted = m0,
      mean_exposed_weighted = mw1,
      mean_unexposed_weighted = mw0
    )
  }
  list(
    evaluated = TRUE,
    warning = NA_character_,
    rule = rule,
    covariates = rows
  )
}

gcomp_point <- function(dat, y, a, x, measure, target) {
  fit <- fit_outcome(dat, y, a, x)
  target_rows <- switch(
    target,
    ATE = rep(TRUE, nrow(dat)),
    ATT = dat[[a]] == 1,
    ATC = dat[[a]] == 0,
    failed("unsupported_target")
  )
  target_dat <- dat[target_rows, , drop = FALSE]
  if (nrow(target_dat) < 1) {
    failed("empty_target_subset")
  }
  p1 <- predict_a(fit, target_dat, a, 1)
  p0 <- predict_a(fit, target_dat, a, 0)
  r1 <- finite_or_fail(mean(p1))
  r0 <- finite_or_fail(mean(p0))
  list(
    estimate = contrast(r1, r0, measure),
    r1 = r1,
    r0 = r0,
    predicted_both_exposures = TRUE,
    estimator = "g_computation"
  )
}

iptw_point <- function(dat, y, a, x, measure, stabilized) {
  yv <- dat[[y]]
  av <- dat[[a]]
  ps_fit <- fit_ps(dat, a, x)
  ps <- ps_scores(ps_fit, dat)
  pos <- positivity_guard(ps)
  w <- iptw_weights(av, ps, stabilized)
  risks <- hajek_risks(yv, av, w)
  list(
    estimate = contrast(risks$r1, risks$r0, measure),
    r1 = risks$r1,
    r0 = risks$r0,
    ps = ps,
    weights = w,
    ps_min = pos$ps_min,
    ps_max = pos$ps_max,
    positivity_warning = pos$positivity_warning,
    ess_overall = ess(w),
    ess_exposed = ess_arm(w, av == 1),
    ess_unexposed = ess_arm(w, av == 0),
    predicted_both_exposures = FALSE,
    estimator = "iptw_hajek",
    doubly_robust = FALSE,
    balance = balance_smd(dat, a, x, w)
  )
}

overlap_point <- function(dat, y, a, x, measure) {
  yv <- dat[[y]]
  av <- dat[[a]]
  ps_fit <- fit_ps(dat, a, x)
  ps <- ps_scores(ps_fit, dat)
  pos <- positivity_guard(ps)
  w <- overlap_weights(av, ps)
  risks <- hajek_risks(yv, av, w)
  list(
    estimate = contrast(risks$r1, risks$r0, measure),
    r1 = risks$r1,
    r0 = risks$r0,
    ps = ps,
    weights = w,
    ps_min = pos$ps_min,
    ps_max = pos$ps_max,
    positivity_warning = pos$positivity_warning,
    ess_overall = ess(w),
    ess_exposed = ess_arm(w, av == 1),
    ess_unexposed = ess_arm(w, av == 0),
    predicted_both_exposures = FALSE,
    estimator = "overlap_weighted_hajek",
    doubly_robust = FALSE,
    target = "overlap",
    balance = balance_smd(dat, a, x, w)
  )
}

aipw_point <- function(dat, y, a, x, measure) {
  yv <- dat[[y]]
  av <- dat[[a]]
  out_fit <- fit_outcome(dat, y, a, x)
  ps_fit <- fit_ps(dat, a, x)
  mu1 <- predict_a(out_fit, dat, a, 1)
  mu0 <- predict_a(out_fit, dat, a, 0)
  ps <- ps_scores(ps_fit, dat)
  pos <- positivity_guard(ps)
  aug1 <- av / ps * (yv - mu1)
  aug0 <- (1 - av) / (1 - ps) * (yv - mu0)
  if (any(!is.finite(aug1)) || any(!is.finite(aug0))) {
    failed("aipw_augmentation_failed")
  }
  r1 <- finite_or_fail(mean(mu1 + aug1))
  r0 <- finite_or_fail(mean(mu0 + aug0))
  w_diag <- iptw_weights(av, ps, TRUE)
  list(
    estimate = contrast(r1, r0, measure),
    r1 = r1,
    r0 = r0,
    ps = ps,
    mu1 = mu1,
    mu0 = mu0,
    augmentation_mean_abs = mean(abs(aug1)) + mean(abs(aug0)),
    ps_min = pos$ps_min,
    ps_max = pos$ps_max,
    positivity_warning = pos$positivity_warning,
    ess_overall = ess(w_diag),
    ess_exposed = ess_arm(w_diag, av == 1),
    ess_unexposed = ess_arm(w_diag, av == 0),
    predicted_both_exposures = TRUE,
    estimator = "aipw",
    doubly_robust = TRUE,
    augmentation_applied = TRUE,
    not_iptw_exposure_only_glm = TRUE,
    weights = w_diag,
    balance = balance_smd(dat, a, x, w_diag)
  )
}

logistic_or <- function(dat, y, a, x, variance) {
  fit <- fit_outcome(dat, y, a, x)
  cf <- stats::coef(fit)
  if (!a %in% names(cf)) {
    failed("exposure_coef_missing")
  }
  beta <- finite_or_fail(unname(cf[[a]]))
  vc <- tryCatch(stats::vcov(fit), error = function(e) failed("vcov_failed"))
  var_method <- "glm_wald"
  if (identical(variance, "sandwich_hc0")) {
    if (!requireNamespace("sandwich", quietly = TRUE)) {
      failed("missing_r_package_sandwich")
    }
    vc <- tryCatch(
      sandwich::vcovHC(fit, type = "HC0"),
      error = function(e) failed("sandwich_failed")
    )
    var_method <- "sandwich_hc0"
  }
  if (!a %in% colnames(vc) || !is.finite(vc[a, a]) || vc[a, a] < 0) {
    failed("vcov_failed")
  }
  se <- sqrt(vc[a, a])
  if (!is.finite(se)) {
    failed("vcov_failed")
  }
  z <- stats::qnorm(0.975)
  or <- finite_or_fail(exp(beta))
  lo <- finite_or_fail(exp(beta - z * se))
  hi <- finite_or_fail(exp(beta + z * se))
  if (lo > hi) {
    failed("invalid_ci")
  }
  list(
    estimate = or,
    ci_lower = lo,
    ci_upper = hi,
    coef = beta,
    se = se,
    variance_method = var_method,
    estimator = "logistic_glm",
    doubly_robust = FALSE
  )
}

logistic_log_or <- function(dat, y, a, x) {
  fml <- make_formula(y, c(a, x))
  mm <- tryCatch(
    stats::model.matrix(fml, data = dat),
    error = function(e) failed("singular_fit")
  )
  if (is.null(mm) || !is.matrix(mm) || nrow(mm) != nrow(dat) || ncol(mm) < 2) {
    failed("singular_fit")
  }
  if (any(!is.finite(mm))) {
    failed("singular_fit")
  }
  if (qr(mm)$rank < ncol(mm)) {
    failed("singular_fit")
  }
  fit <- fit_outcome(dat, y, a, x)
  cf <- stats::coef(fit)
  if (!a %in% names(cf)) {
    failed("exposure_coef_missing")
  }
  beta <- finite_or_fail(unname(cf[[a]]), "nonfinite_coef")
  vc <- tryCatch(stats::vcov(fit), error = function(e) failed("vcov_failed"))
  if (!a %in% colnames(vc) || !is.finite(vc[a, a]) || vc[a, a] < 0) {
    failed("vcov_failed")
  }
  list(
    coef = beta,
    var = as.numeric(vc[a, a]),
    k = as.integer(ncol(mm)),
    converged = TRUE
  )
}

mice_logged_class <- function(ev) {
  if (is.null(ev) || (is.data.frame(ev) && nrow(ev) == 0)) {
    return("none")
  }
  meths <- tolower(as.character(ev$meth))
  if (any(meths %in% c("collinear"))) {
    return("hard_collinear")
  }
  if (any(meths %in% c("constant"))) {
    return("hard_constant")
  }
  "unclassified"
}

fail_mice_logged <- function(cls) {
  if (identical(cls, "hard_collinear")) {
    failed("mice_logged_collinear")
  }
  if (identical(cls, "hard_constant")) {
    failed("mice_logged_constant")
  }
  if (identical(cls, "unclassified")) {
    failed("mice_logged_event_unclassified")
  }
}

label_set_ok <- function(got_labs, declared_labs) {
  if (is.null(got_labs) || is.null(declared_labs)) {
    return(FALSE)
  }
  got_labs <- as.character(got_labs)
  declared_labs <- as.character(declared_labs)
  if (length(got_labs) != length(declared_labs)) {
    return(FALSE)
  }
  if (length(got_labs) == 0) {
    return(FALSE)
  }
  if (anyNA(got_labs) || anyNA(declared_labs)) {
    return(FALSE)
  }
  if (any(!nzchar(got_labs)) || any(!nzchar(declared_labs))) {
    return(FALSE)
  }
  if (any(duplicated(got_labs)) || any(duplicated(declared_labs))) {
    return(FALSE)
  }
  setequal(got_labs, declared_labs)
}

same_method_vec <- function(got, declared) {
  if (is.null(got) || is.null(declared)) {
    return(FALSE)
  }
  ng <- names(got)
  nd <- names(declared)
  if (!label_set_ok(ng, nd)) {
    return(FALSE)
  }
  g <- as.character(got[nd])
  d <- as.character(declared)
  identical(unname(g), unname(d))
}

same_pred_matrix <- function(got, declared) {
  if (is.null(got) || is.null(declared)) {
    return(FALSE)
  }
  g <- as.matrix(got)
  d <- as.matrix(declared)
  if (!identical(dim(g), dim(d))) {
    return(FALSE)
  }
  rn <- rownames(d)
  cn <- colnames(d)
  grn <- rownames(g)
  gcn <- colnames(g)
  if (!label_set_ok(grn, rn) || !label_set_ok(gcn, cn)) {
    return(FALSE)
  }
  g <- g[rn, cn, drop = FALSE]
  isTRUE(all.equal(as.numeric(g), as.numeric(d), tolerance = 0, check.attributes = FALSE))
}

classify_mice_events <- function(imp, declared_method, declared_pred) {
  cls <- mice_logged_class(imp$loggedEvents)
  method_ok <- same_method_vec(imp$method, declared_method)
  pred_ok <- same_pred_matrix(imp$predictorMatrix, declared_pred)
  if (!method_ok || !pred_ok) {
    if (identical(cls, "none")) {
      failed("mice_predictor_altered")
    }
    fail_mice_logged(cls)
    failed("mice_predictor_altered")
  }
  if (!identical(cls, "none")) {
    fail_mice_logged(cls)
  }
  list(
    class = "none",
    n_logged = if (is.null(imp$loggedEvents)) 0L else as.integer(nrow(imp$loggedEvents))
  )
}

rubin_barnard_pool <- function(betas, vars, n, k, m) {
  if (length(betas) != m || length(vars) != m) {
    failed("imputation_model_failed")
  }
  if (any(!is.finite(betas)) || any(!is.finite(vars)) || any(vars < 0)) {
    failed("nonfinite_estimate")
  }
  qbar <- mean(betas)
  ubar <- mean(vars)
  b <- stats::var(betas)
  if (!is.finite(b)) {
    b <- 0
  }
  t <- ubar + (1 + 1 / m) * b
  if (!is.finite(qbar) || !is.finite(ubar) || !is.finite(t) || t < 0) {
    failed("nonfinite_estimate")
  }
  dfcom <- as.numeric(n) - as.numeric(k)
  if (!is.finite(dfcom) || dfcom <= 0) {
    failed("insufficient_rows")
  }
  lambda <- if (!is.finite(t) || t == 0) 0 else ((1 + 1 / m) * b) / t
  if (!is.finite(lambda) || lambda < 0) {
    failed("nonfinite_estimate")
  }
  tmp <- (1 - lambda) * (1 + dfcom) * dfcom
  denom <- (dfcom + 3) * (m - 1) + (lambda * lambda) * tmp
  if (!is.finite(denom) || denom <= 0) {
    failed("nonfinite_estimate")
  }
  df <- (m - 1) * tmp / denom
  if (!is.finite(df) || df <= 0) {
    failed("nonfinite_estimate")
  }
  tcrit <- stats::qt(0.975, df)
  if (!is.finite(tcrit) || tcrit <= 0) {
    failed("nonfinite_estimate")
  }
  se <- sqrt(t)
  lo_log <- qbar - tcrit * se
  hi_log <- qbar + tcrit * se
  estimate <- finite_or_fail(exp(qbar))
  lo <- finite_or_fail(exp(lo_log))
  hi <- finite_or_fail(exp(hi_log))
  if (lo > hi) {
    failed("invalid_ci")
  }
  list(
    qbar = qbar,
    ubar = ubar,
    b = b,
    t = t,
    df = df,
    lambda = lambda,
    se = se,
    estimate = estimate,
    ci_lower = lo,
    ci_upper = hi,
    dfcom = dfcom
  )
}

chain_aggregate <- function(imp) {
  if (is.null(imp) || is.null(imp$chainMean)) {
    return(list(
      iteration = NA_integer_,
      max_abs_last_chain_mean = NA_real_,
      max_abs_last_chain_var = NA_real_
    ))
  }
  cm <- imp$chainMean
  cv <- imp$chainVar
  last_it <- dim(cm)[2]
  last_mean <- cm[, last_it, , drop = TRUE]
  last_var <- if (is.null(cv)) NA_real_ else cv[, last_it, , drop = TRUE]
  list(
    iteration = as.integer(imp$iteration),
    max_abs_last_chain_mean = as.numeric(max(abs(last_mean), na.rm = TRUE)),
    max_abs_last_chain_var = if (all(is.na(last_var))) NA_real_ else as.numeric(max(abs(last_var), na.rm = TRUE))
  )
}

prepare_mice_data <- function(dat, cfg, y, a, x, n_original) {
  if (length(x) < 1) {
    failed("mice_requires_covariates")
  }
  yv <- suppressWarnings(as.numeric(dat[[y]]))
  av <- suppressWarnings(as.numeric(dat[[a]]))
  if (length(yv) != n_original || length(av) != n_original) {
    failed("non_numeric_binary")
  }
  if (any(is.na(yv)) || any(!is.finite(yv)) || any(is.na(av)) || any(!is.finite(av))) {
    failed("missing_exposure_or_outcome")
  }
  if (!is_binary01(yv) || !is_binary01(av)) {
    failed("non_binary_01")
  }
  dat[[y]] <- yv
  dat[[a]] <- av
  if (length(unique(av)) < 2) {
    failed("empty_exposure_arm")
  }
  if (length(unique(yv)) < 2) {
    failed("outcome_no_variation")
  }
  n_missing_cov <- list()
  for (nm in x) {
    v <- dat[[nm]]
    if (is.character(v) || is.factor(v)) {
      stripped <- trimws(as.character(v))
      if (all(!nzchar(stripped) | is.na(stripped))) {
        failed("covariate_all_missing")
      }
      failed("non_numeric_covariate")
    }
    if (is.logical(v)) {
      if (all(is.na(v))) {
        failed("covariate_all_missing")
      }
      failed("non_numeric_covariate")
    }
    if (!is_numeric_cov(v)) {
      failed("non_numeric_covariate")
    }
    vnum <- suppressWarnings(as.numeric(v))
    if (length(vnum) != n_original) {
      failed("non_numeric_covariate")
    }
    obs_mask <- !is.na(vnum)
    obs <- vnum[obs_mask]
    if (any(!is.finite(obs))) {
      failed("non_numeric_covariate")
    }
    n_miss <- as.integer(sum(!obs_mask))
    n_missing_cov[[nm]] <- n_miss
    if (n_miss == n_original || length(obs) == 0) {
      failed("covariate_all_missing")
    }
    if (n_miss > 0 && length(obs) < 2) {
      failed("covariate_no_donors")
    }
    if (length(unique(obs)) < 2) {
      failed("covariate_constant")
    }
    dat[[nm]] <- vnum
  }
  analytic <- dat[, c(y, a, x), drop = FALSE]
  cc <- stats::complete.cases(analytic)
  n_cc <- as.integer(sum(cc))
  if (n_cc >= 2) {
    mm <- tryCatch(
      stats::model.matrix(make_formula(y, c(a, x)), data = dat[cc, , drop = FALSE]),
      error = function(e) NULL
    )
    if (is.null(mm) || !is.matrix(mm) || qr(mm)$rank < ncol(mm)) {
      failed("singular_fit")
    }
  }
  list(
    dat = dat,
    n_original = n_original,
    n_analyzed = n_original,
    n_excluded = 0L,
    events = as.integer(sum(yv == 1)),
    n_exposed = as.integer(sum(av == 1)),
    n_unexposed = as.integer(sum(av == 0)),
    events_exposed = as.integer(sum(av == 1 & yv == 1)),
    events_unexposed = as.integer(sum(av == 0 & yv == 1)),
    n_missing_cov = n_missing_cov,
    n_missing_total = as.integer(sum(unlist(n_missing_cov)))
  )
}

if (!exists("rf_mice_impute", mode = "function")) {
  rf_mice_impute <- function(...) {
    mice::mice(...)
  }
}
if (!exists("rf_mice_fit_ok", mode = "function")) {
  rf_mice_fit_ok <- function(i, m) TRUE
}

run_mice_imputations <- function(analytic, method_vec, pred, m, maxit, seed) {
  if (!requireNamespace("mice", quietly = TRUE)) {
    failed("missing_r_package_mice")
  }
  imp <- withCallingHandlers(
    tryCatch(
      rf_mice_impute(
        analytic,
        m = as.integer(m),
        maxit = as.integer(maxit),
        seed = as.integer(seed),
        method = method_vec,
        predictorMatrix = pred,
        printFlag = FALSE
      ),
      error = function(e) {
        msg <- conditionMessage(e)
        if (grepl("^[a-z0-9_]+$", msg, perl = TRUE)) {
          failed(msg)
        }
        if (grepl("donor", msg, ignore.case = TRUE)) {
          failed("mice_no_donors")
        }
        failed("mice_failed")
      }
    ),
    warning = function(w) {
      msg <- conditionMessage(w)
      if (grepl("logged events", msg, ignore.case = TRUE)) {
        invokeRestart("muffleWarning")
      } else if (grepl("number of logged", msg, ignore.case = TRUE)) {
        invokeRestart("muffleWarning")
      } else {
        invokeRestart("muffleWarning")
      }
    }
  )
  if (is.null(imp)) {
    failed("mice_failed")
  }
  log_info <- classify_mice_events(imp, method_vec, pred)
  list(imp = imp, log_info = log_info)
}

fit_completed_imputations <- function(dat, cfg, m, completed_list) {
  y <- cfg$outcome_var
  a <- cfg$exposure_var
  x <- cfg$covariates
  analytic_cols <- c(y, a, x)
  betas <- rep(NA_real_, m)
  vars <- rep(NA_real_, m)
  ks <- rep(NA_integer_, m)
  for (i in seq_len(m)) {
    LOCAL_FAILED$extra <- list(
      imputation = list(
        m_attempted = as.integer(m),
        m_successful = as.integer(i - 1L),
        failed_index = as.integer(i)
      )
    )
    if (!isTRUE(rf_mice_fit_ok(i, m))) {
      failed("glm_not_converged")
    }
    di <- completed_list[[i]]
    if (is.null(di) || !is.data.frame(di) || nrow(di) != nrow(dat)) {
      failed("imputation_incomplete")
    }
    used <- di[, analytic_cols, drop = FALSE]
    if (any(!stats::complete.cases(used))) {
      failed("imputation_incomplete")
    }
    fit_i <- tryCatch(
      logistic_log_or(used, y, a, x),
      error = function(e) {
        code <- LOCAL_FAILED$code
        if (is.null(code) || !nzchar(code)) {
          code <- "imputation_model_failed"
        }
        LOCAL_FAILED$code <- code
        LOCAL_FAILED$extra <- list(
          imputation = list(
            m_attempted = as.integer(m),
            m_successful = as.integer(i - 1L),
            failed_index = as.integer(i)
          )
        )
        stop(code, call. = FALSE)
      }
    )
    betas[[i]] <- fit_i$coef
    vars[[i]] <- fit_i$var
    ks[[i]] <- fit_i$k
  }
  if (length(unique(ks)) != 1 || !is.finite(ks[[1]])) {
    failed("singular_fit")
  }
  LOCAL_FAILED$extra <- NULL
  list(betas = betas, vars = vars, k = as.integer(ks[[1]]))
}

analyze_mice <- function(cfg, prep) {
  dat <- prep$dat
  y <- cfg$outcome_var
  a <- cfg$exposure_var
  x <- cfg$covariates
  m <- as.integer(cfg$imputation_m)
  maxit <- as.integer(cfg$imputation_maxit)
  seed <- as.integer(cfg$imputation_seed)
  method_name <- scalar_chr(cfg$imputation_method, "pmm")
  if (!identical(method_name, "pmm")) {
    failed("unsupported_imputation_method")
  }
  if (!requireNamespace("mice", quietly = TRUE)) {
    failed("missing_r_package_mice")
  }
  analytic_cols <- c(y, a, x)
  analytic <- dat[, analytic_cols, drop = FALSE]
  n_miss <- prep$n_missing_total
  no_missing <- isTRUE(n_miss == 0)
  method_vec <- rep("", length(analytic_cols))
  names(method_vec) <- analytic_cols
  if (!no_missing) {
    for (nm in x) {
      if (prep$n_missing_cov[[nm]] > 0) {
        method_vec[[nm]] <- "pmm"
      }
    }
  }
  pred <- matrix(1, length(analytic_cols), length(analytic_cols), dimnames = list(analytic_cols, analytic_cols))
  diag(pred) <- 0
  completed <- vector("list", m)
  log_info <- list(class = "none", n_logged = 0L)
  chain <- list(iteration = NA_integer_, max_abs_last_chain_mean = NA_real_, max_abs_last_chain_var = NA_real_)
  if (no_missing) {
    for (i in seq_len(m)) {
      completed[[i]] <- analytic
    }
  } else {
    run <- run_mice_imputations(analytic, method_vec, pred, m, maxit, seed)
    imp <- run$imp
    log_info <- run$log_info
    chain <- chain_aggregate(imp)
    for (i in seq_len(m)) {
      completed[[i]] <- tryCatch(
        mice::complete(imp, i),
        error = function(e) failed("imputation_incomplete")
      )
    }
  }
  fits <- fit_completed_imputations(dat, cfg, m, completed)
  pooled <- rubin_barnard_pool(fits$betas, fits$vars, prep$n_analyzed, fits$k, m)
  mice_ver <- as.character(utils::packageVersion("mice"))
  imputations <- lapply(seq_len(m), function(i) {
    list(
      index = jsonlite::unbox(as.integer(i)),
      log_or = jsonlite::unbox(fits$betas[[i]]),
      variance = jsonlite::unbox(fits$vars[[i]]),
      converged = jsonlite::unbox(TRUE)
    )
  })
  missing_cov <- lapply(x, function(nm) jsonlite::unbox(as.integer(prep$n_missing_cov[[nm]])))
  names(missing_cov) <- x
  note <- paste(
    "algorithmic completion is not MAR justification or proven imputation-chain convergence;",
    "users must review. This route is ordinary logistic MICE+PMM with Rubin/Barnard-Rubin",
    "pooling of the log odds ratio only; not general MI, clustered pooling, or Firth pooling."
  )
  primary_diag <- list(
    reason = NA_character_,
    strategy = jsonlite::unbox("multivariable"),
    estimator = jsonlite::unbox("mice_logistic_glm"),
    variance_method = jsonlite::unbox("rubin_barnard_rubin"),
    doubly_robust = jsonlite::unbox(FALSE),
    method = jsonlite::unbox("logistic"),
    log_or = jsonlite::unbox(pooled$qbar),
    fit_converged = jsonlite::unbox(TRUE)
  )
  primary <- list(
    status = jsonlite::unbox("ok"),
    estimate = jsonlite::unbox(pooled$estimate),
    ci_lower = jsonlite::unbox(pooled$ci_lower),
    ci_upper = jsonlite::unbox(pooled$ci_upper),
    effect_measure = jsonlite::unbox("OR"),
    n = jsonlite::unbox(prep$n_analyzed),
    events = jsonlite::unbox(prep$events),
    diagnostics = primary_diag
  )
  result_cells <- list(
    primary_estimate = cell(pooled$estimate, unit_for("OR"), "conditional odds ratio"),
    primary_ci_lower = cell(pooled$ci_lower, unit_for("OR"), "95% Rubin-Barnard-Rubin t CI lower"),
    primary_ci_upper = cell(pooled$ci_upper, unit_for("OR"), "95% Rubin-Barnard-Rubin t CI upper"),
    n_total = cell(prep$n_original, "count", "original rows"),
    n_analyzed = cell(prep$n_analyzed, "count", "analyzed rows"),
    events = cell(prep$events, "count", "events"),
    log_or = cell(pooled$qbar, "log_odds_ratio", "pooled log odds ratio")
  )
  diagnostics <- list(
    n_original = jsonlite::unbox(prep$n_original),
    n_analyzed = jsonlite::unbox(prep$n_analyzed),
    n_excluded_missing = jsonlite::unbox(prep$n_excluded),
    n_exposed = jsonlite::unbox(prep$n_exposed),
    n_unexposed = jsonlite::unbox(prep$n_unexposed),
    events_exposed = jsonlite::unbox(prep$events_exposed),
    events_unexposed = jsonlite::unbox(prep$events_unexposed),
    covariates = as.list(x),
    missing_data = jsonlite::unbox("mice"),
    target = jsonlite::unbox("conditional"),
    variance_method = jsonlite::unbox("rubin_barnard_rubin"),
    estimator = jsonlite::unbox("mice_logistic_glm"),
    doubly_robust = jsonlite::unbox(FALSE),
    log_or_coef = jsonlite::unbox(pooled$qbar),
    primary_method = jsonlite::unbox("logistic"),
    fit_converged = jsonlite::unbox(TRUE),
    mice_version = jsonlite::unbox(mice_ver),
    r_version = jsonlite::unbox(paste(R.version$major, R.version$minor, sep = ".")),
    imputation = list(
      method = jsonlite::unbox("pmm"),
      m_requested = jsonlite::unbox(as.integer(m)),
      m_attempted = jsonlite::unbox(as.integer(m)),
      m_successful = jsonlite::unbox(as.integer(m)),
      maxit = jsonlite::unbox(as.integer(maxit)),
      seed = jsonlite::unbox(as.integer(seed)),
      no_missing_to_impute = jsonlite::unbox(no_missing),
      logged_event_class = jsonlite::unbox(log_info$class),
      n_logged_events = jsonlite::unbox(as.integer(log_info$n_logged)),
      note = jsonlite::unbox(note)
    ),
    pooling = list(
      method = jsonlite::unbox("rubin_barnard_rubin"),
      log_or = jsonlite::unbox(pooled$qbar),
      within_variance = jsonlite::unbox(pooled$ubar),
      between_variance = jsonlite::unbox(pooled$b),
      total_variance = jsonlite::unbox(pooled$t),
      df = jsonlite::unbox(pooled$df),
      fmi = jsonlite::unbox(pooled$lambda),
      n = jsonlite::unbox(as.integer(prep$n_analyzed)),
      k = jsonlite::unbox(as.integer(fits$k)),
      dfcom = jsonlite::unbox(pooled$dfcom)
    ),
    imputations = imputations,
    missing = list(
      covariates = missing_cov,
      exposure = jsonlite::unbox(0L),
      outcome = jsonlite::unbox(0L),
      total_covariate = jsonlite::unbox(as.integer(n_miss))
    ),
    chain = list(
      iteration = jsonlite::unbox(chain$iteration),
      max_abs_last_chain_mean = jsonlite::unbox(chain$max_abs_last_chain_mean),
      max_abs_last_chain_var = jsonlite::unbox(chain$max_abs_last_chain_var),
      note = jsonlite::unbox("aggregate chain summaries are not proof of imputation-chain convergence or MAR")
    )
  )
  list(primary = primary, result_cells = result_cells, software = software_info(), diagnostics = diagnostics)
}

# logistf 1.26.1 defaults (logistf.control / logistpl.control). Used when the
# package is present and as explicit inspection tolerances.
FIRTH_FIT_MAXIT <- 25L
FIRTH_FIT_LCONV <- 0.00001
FIRTH_FIT_GCONV <- 0.00001
FIRTH_FIT_XCONV <- 0.00001
FIRTH_PL_MAXIT <- 100L
FIRTH_PL_LCONV <- 0.00001
FIRTH_PL_XCONV <- 0.00001

firth_warn_to_code <- function(msg) {
  if (grepl("singular|rank-deficient|not defined", msg, ignore.case = TRUE)) {
    return("singular_fit")
  }
  NULL
}

firth_control_args <- function() {
  if (requireNamespace("logistf", quietly = TRUE)) {
    return(list(
      fit = logistf::logistf.control(
        maxit = FIRTH_FIT_MAXIT,
        lconv = FIRTH_FIT_LCONV,
        gconv = FIRTH_FIT_GCONV,
        xconv = FIRTH_FIT_XCONV
      ),
      pl = logistf::logistpl.control(
        maxit = FIRTH_PL_MAXIT,
        lconv = FIRTH_PL_LCONV,
        xconv = FIRTH_PL_XCONV
      )
    ))
  }
  list(
    fit = list(maxit = FIRTH_FIT_MAXIT, lconv = FIRTH_FIT_LCONV, gconv = FIRTH_FIT_GCONV, xconv = FIRTH_FIT_XCONV),
    pl = list(maxit = FIRTH_PL_MAXIT, lconv = FIRTH_PL_LCONV, xconv = FIRTH_PL_XCONV)
  )
}

# Default fitter. Tests may prepend a replacement; do not treat emission as execution.
if (!exists("rf_firth_fit", mode = "function")) {
  rf_firth_fit <- function(...) {
    if (!requireNamespace("logistf", quietly = TRUE)) {
      failed("missing_r_package_logistf")
    }
    logistf::logistf(...)
  }
}

firth_named <- function(vec, name, idx) {
  if (!is.null(names(vec)) && name %in% names(vec)) {
    return(unname(vec[[name]]))
  }
  if (length(vec) >= idx) {
    return(unname(vec[[idx]]))
  }
  NA_real_
}

inspect_firth_convergence <- function(fit, control, plcontrol, exposure, exposure_idx) {
  conv <- as.numeric(unname(fit$conv))
  if (length(conv) != 3 || any(!is.finite(conv))) {
    failed("firth_not_converged")
  }
  if (!(isTRUE(conv[[1]] <= control$lconv) && isTRUE(conv[[2]] <= control$gconv) && isTRUE(conv[[3]] <= control$xconv))) {
    failed("firth_not_converged")
  }
  full_iter <- NA_integer_
  if (!is.null(fit$iter)) {
    if (!is.null(names(fit$iter)) && "full" %in% names(fit$iter)) {
      full_iter <- as.integer(unname(fit$iter[["full"]]))
    } else {
      full_iter <- as.integer(unname(fit$iter[[1]]))
    }
  }
  if (!is.finite(full_iter) || full_iter >= control$maxit) {
    failed("firth_not_converged")
  }
  mci <- NA_character_
  if (!is.null(fit$method.ci)) {
    if (!is.null(names(fit$method.ci)) && exposure %in% names(fit$method.ci)) {
      mci <- as.character(unname(fit$method.ci[[exposure]]))
    } else if (length(fit$method.ci) >= exposure_idx) {
      mci <- as.character(unname(fit$method.ci[[exposure_idx]]))
    }
  }
  if (!identical(mci, "Profile Likelihood")) {
    failed("firth_profile_not_converged")
  }
  pl_iter <- fit$pl.iter
  if (is.null(pl_iter)) {
    failed("firth_profile_not_converged")
  }
  pl_mat <- as.matrix(pl_iter)
  if (nrow(pl_mat) < exposure_idx || ncol(pl_mat) < 2) {
    failed("firth_profile_not_converged")
  }
  lower_iter <- as.numeric(pl_mat[exposure_idx, 1])
  upper_iter <- as.numeric(pl_mat[exposure_idx, 2])
  if (!is.finite(lower_iter) || !is.finite(upper_iter) || lower_iter >= plcontrol$maxit || upper_iter >= plcontrol$maxit) {
    failed("firth_profile_not_converged")
  }
  pl_conv <- fit$pl.conv
  if (is.null(pl_conv)) {
    failed("firth_profile_not_converged")
  }
  pc <- as.matrix(pl_conv)
  row <- NULL
  rn <- rownames(pc)
  if (!is.null(rn) && as.character(exposure_idx) %in% rn) {
    row <- as.numeric(pc[as.character(exposure_idx), ])
  } else if (nrow(pc) == 1) {
    row <- as.numeric(pc[1, ])
  }
  if (is.null(row) || length(row) < 4 || any(!is.finite(row))) {
    failed("firth_profile_not_converged")
  }
  if (!(isTRUE(row[[1]] <= plcontrol$lconv) && isTRUE(row[[3]] <= plcontrol$lconv) &&
        isTRUE(row[[2]] <= plcontrol$xconv) && isTRUE(row[[4]] <= plcontrol$xconv))) {
    failed("firth_profile_not_converged")
  }
  list(
    conv = conv,
    full_iter = full_iter,
    pl_lower_iter = lower_iter,
    pl_upper_iter = upper_iter,
    pl_conv = row
  )
}

firth_logistic_or <- function(dat, y, a, x) {
  fml <- make_formula(y, c(a, x))
  mm <- tryCatch(
    stats::model.matrix(fml, data = dat),
    error = function(e) failed("singular_fit")
  )
  if (is.null(mm) || !is.matrix(mm) || nrow(mm) != nrow(dat) || ncol(mm) < 2) {
    failed("singular_fit")
  }
  if (any(!is.finite(mm))) {
    failed("singular_fit")
  }
  if (qr(mm)$rank < ncol(mm)) {
    failed("singular_fit")
  }
  if (!a %in% colnames(mm)) {
    failed("exposure_coef_missing")
  }
  exposure_idx <- as.integer(match(a, colnames(mm)))
  ctrls <- firth_control_args()
  control <- ctrls$fit
  plcontrol <- ctrls$pl
  warn_code <- NULL
  fit <- withCallingHandlers(
    tryCatch(
      rf_firth_fit(
        formula = fml,
        data = dat,
        firth = TRUE,
        pl = TRUE,
        alpha = 0.05,
        control = control,
        plcontrol = plcontrol,
        plconf = exposure_idx,
        flic = FALSE
      ),
      error = function(e) {
        msg <- conditionMessage(e)
        if (grepl("^[a-z0-9_]+$", msg, perl = TRUE)) {
          failed(msg)
        }
        mapped <- firth_warn_to_code(msg)
        if (!is.null(mapped)) {
          failed(mapped)
        }
        failed("model_fit_failed")
      }
    ),
    warning = function(w) {
      mapped <- firth_warn_to_code(conditionMessage(w))
      if (!is.null(mapped)) {
        warn_code <<- mapped
      }
      invokeRestart("muffleWarning")
    }
  )
  if (!is.null(warn_code)) {
    failed(warn_code)
  }
  if (is.null(fit)) {
    failed("model_fit_failed")
  }
  conv_info <- inspect_firth_convergence(fit, control, plcontrol, a, exposure_idx)
  cf <- fit$coefficients
  beta <- finite_or_fail(firth_named(cf, a, exposure_idx), "nonfinite_coef")
  lo_beta <- finite_or_fail(firth_named(fit$ci.lower, a, exposure_idx), "nonfinite_estimate")
  hi_beta <- finite_or_fail(firth_named(fit$ci.upper, a, exposure_idx), "nonfinite_estimate")
  or <- finite_or_fail(exp(beta))
  lo <- finite_or_fail(exp(lo_beta))
  hi <- finite_or_fail(exp(hi_beta))
  if (lo > hi) {
    failed("invalid_ci")
  }
  pll <- NA_real_
  if (!is.null(fit$loglik)) {
    if (!is.null(names(fit$loglik)) && "full" %in% names(fit$loglik)) {
      pll <- as.numeric(unname(fit$loglik[["full"]]))
    } else {
      pll <- as.numeric(unname(fit$loglik[[1]]))
    }
  }
  if (!is.finite(pll)) {
    failed("nonfinite_estimate")
  }
  logistf_ver <- if (requireNamespace("logistf", quietly = TRUE)) {
    as.character(utils::packageVersion("logistf"))
  } else {
    NA_character_
  }
  list(
    estimate = or,
    ci_lower = lo,
    ci_upper = hi,
    coef = beta,
    penalized_loglik = pll,
    variance_method = "firth_profile_likelihood",
    estimator = "firth_logistic",
    doubly_robust = FALSE,
    fit_converged = TRUE,
    profile_converged = TRUE,
    conv = conv_info$conv,
    full_iter = conv_info$full_iter,
    pl_lower_iter = conv_info$pl_lower_iter,
    pl_upper_iter = conv_info$pl_upper_iter,
    logistf_version = logistf_ver
  )
}

point_only <- function(dat, cfg) {
  y <- cfg$outcome_var
  a <- cfg$exposure_var
  x <- cfg$covariates
  strategy <- cfg$strategy
  measure <- cfg$measure
  if (identical(strategy, "gcomp")) {
    return(gcomp_point(dat, y, a, x, measure, cfg$target))
  }
  if (identical(strategy, "iptw")) {
    return(iptw_point(dat, y, a, x, measure, cfg$stabilized))
  }
  if (identical(strategy, "overlap")) {
    return(overlap_point(dat, y, a, x, measure))
  }
  if (identical(strategy, "doubly_robust")) {
    return(aipw_point(dat, y, a, x, measure))
  }
  failed("unsupported_strategy")
}

bootstrap_refit <- function(dat, cfg) {
  reps <- cfg$bootstrap_reps
  seed <- cfg$bootstrap_seed
  set.seed(as.integer(seed))
  n <- nrow(dat)
  est <- rep(NA_real_, reps)
  valid <- logical(reps)
  for (b in seq_len(reps)) {
    idx <- sample.int(n, n, replace = TRUE)
    boot <- dat[idx, , drop = FALSE]
    LOCAL_FAILED$code <- NULL
    val <- tryCatch(
      {
        point_only(boot, cfg)$estimate
      },
      error = function(e) NA_real_
    )
    if (length(val) == 1 && is.numeric(val) && is.finite(val)) {
      est[[b]] <- val
      valid[[b]] <- TRUE
    }
  }
  n_valid <- sum(valid)
  n_fail <- reps - n_valid
  if (n_valid != reps) {
    failed("bootstrap_resample_failed", extra = list(
      bootstrap = list(
        attempted = as.integer(reps),
        success = as.integer(n_valid),
        failure = as.integer(n_fail)
      )
    ))
  }
  draws <- est[valid]
  lo <- finite_or_fail(as.numeric(stats::quantile(draws, 0.025, names = FALSE, type = 7)))
  hi <- finite_or_fail(as.numeric(stats::quantile(draws, 0.975, names = FALSE, type = 7)))
  list(
    ci_lower = lo,
    ci_upper = hi,
    n_valid = n_valid,
    n_requested = reps,
    n_attempted = reps,
    n_success = n_valid,
    n_failure = 0L,
    seed = as.integer(seed),
    variance_method = "bootstrap_iid_refit_nuisance",
    refit_nuisance = TRUE,
    width = hi - lo
  )
}

bootstrap_fixed_row_weights <- function(dat, cfg, orig) {
  if (!isTRUE(cfg$test_mode)) {
    return(NULL)
  }
  if (!cfg$strategy %in% c("iptw", "overlap", "doubly_robust")) {
    return(NULL)
  }
  reps <- cfg$bootstrap_reps
  seed <- cfg$bootstrap_seed
  set.seed(as.integer(seed))
  n <- nrow(dat)
  y <- dat[[cfg$outcome_var]]
  a <- dat[[cfg$exposure_var]]
  est <- rep(NA_real_, reps)
  valid <- logical(reps)
  for (b in seq_len(reps)) {
    idx <- sample.int(n, n, replace = TRUE)
    val <- tryCatch(
      {
        if (identical(cfg$strategy, "doubly_robust")) {
          yb <- y[idx]
          ab <- a[idx]
          psb <- orig$ps[idx]
          mu1b <- orig$mu1[idx]
          mu0b <- orig$mu0[idx]
          r1 <- mean(mu1b + ab / psb * (yb - mu1b))
          r0 <- mean(mu0b + (1 - ab) / (1 - psb) * (yb - mu0b))
          contrast(r1, r0, cfg$measure)
        } else {
          risks <- hajek_risks(y[idx], a[idx], orig$weights[idx])
          contrast(risks$r1, risks$r0, cfg$measure)
        }
      },
      error = function(e) NA_real_
    )
    if (length(val) == 1 && is.numeric(val) && is.finite(val)) {
      est[[b]] <- val
      valid[[b]] <- TRUE
    }
  }
  draws <- est[valid]
  if (length(draws) < 10) {
    return(NULL)
  }
  lo <- as.numeric(stats::quantile(draws, 0.025, names = FALSE, type = 7))
  hi <- as.numeric(stats::quantile(draws, 0.975, names = FALSE, type = 7))
  list(
    ci_lower = lo,
    ci_upper = hi,
    width = hi - lo,
    n_valid = length(draws),
    refit_nuisance = FALSE
  )
}

check_and_prepare <- function(dat, cfg) {
  y <- cfg$outcome_var
  a <- cfg$exposure_var
  x <- cfg$covariates
  needed <- c(y, a, x)
  if (!is.null(cfg$id_var)) {
    needed <- c(needed, cfg$id_var)
  }
  missing_cols <- setdiff(needed, names(dat))
  if (length(missing_cols) > 0) {
    failed("missing_columns")
  }
  if (!is.null(cfg$id_var)) {
    idv <- dat[[cfg$id_var]]
    if (any(is.na(idv)) || any(duplicated(idv))) {
      failed("repeated_subjects_unsupported")
    }
  }
  n_original <- nrow(dat)
  if (identical(cfg$missing_data, "mice")) {
    return(prepare_mice_data(dat, cfg, y, a, x, n_original))
  }
  used <- dat[, needed, drop = FALSE]
  cc <- stats::complete.cases(used)
  n_excluded <- as.integer(sum(!cc))
  if (identical(cfg$missing_data, "error") && n_excluded > 0) {
    failed("missing_values_present")
  }
  dat <- dat[cc, , drop = FALSE]
  n_analyzed <- nrow(dat)
  if (n_analyzed < 2) {
    failed("insufficient_rows")
  }
  yv <- suppressWarnings(as.numeric(dat[[y]]))
  av <- suppressWarnings(as.numeric(dat[[a]]))
  if (any(!is.finite(yv)) || any(!is.finite(av))) {
    failed("non_numeric_binary")
  }
  if (!is_binary01(yv) || !is_binary01(av)) {
    failed("non_binary_01")
  }
  dat[[y]] <- yv
  dat[[a]] <- av
  if (length(unique(av)) < 2) {
    failed("empty_exposure_arm")
  }
  if (length(unique(yv)) < 2) {
    failed("outcome_no_variation")
  }
  categorical_levels <- list()
  for (nm in x) {
    v <- dat[[nm]]
    if (nm %in% cfg$categorical_covariates) {
      values <- as.character(v)
      levs <- sort(unique(values), method = "radix")
      if (length(levs) > 20) {
        failed("too_many_levels")
      }
      if (length(levs) < 1) {
        failed("covariate_all_missing")
      }
      counts <- table(values)
      most_frequent <- names(counts)[counts == max(counts)]
      reference <- sort(most_frequent, method = "radix")[[1]]
      dat[[nm]] <- factor(values, levels = levs)
      dat[[nm]] <- stats::relevel(dat[[nm]], ref = reference)
      categorical_levels[[nm]] <- list(levels = as.list(levs), reference = reference)
    } else if (!is_numeric_cov(v) || any(!is.finite(v))) {
      failed("non_numeric_covariate")
    }
  }
  list(
    dat = dat,
    n_original = n_original,
    n_analyzed = n_analyzed,
    n_excluded = n_excluded,
    events = as.integer(sum(yv == 1)),
    n_exposed = as.integer(sum(av == 1)),
    n_unexposed = as.integer(sum(av == 0)),
    events_exposed = as.integer(sum(av == 1 & yv == 1)),
    events_unexposed = as.integer(sum(av == 0 & yv == 1)),
    categorical_levels = categorical_levels
  )
}

unit_for <- function(measure) {
  if (identical(measure, "OR")) return("odds_ratio")
  if (identical(measure, "RD")) return("risk_difference")
  if (identical(measure, "RR")) return("risk_ratio")
  "unknown"
}

label_for <- function(strategy, measure) {
  if (identical(measure, "OR")) {
    return("conditional odds ratio")
  }
  if (identical(strategy, "gcomp")) {
    return(if (identical(measure, "RD")) "standardized risk difference" else "standardized risk ratio")
  }
  if (identical(strategy, "iptw")) {
    return(if (identical(measure, "RD")) "IPTW risk difference" else "IPTW risk ratio")
  }
  if (identical(strategy, "overlap")) {
    return(if (identical(measure, "RD")) "overlap-weighted risk difference" else "overlap-weighted risk ratio")
  }
  if (identical(strategy, "doubly_robust")) {
    return(if (identical(measure, "RD")) "AIPW risk difference" else "AIPW risk ratio")
  }
  measure
}

software_info <- function() {
  pkg_ver <- function(name) {
    if (requireNamespace(name, quietly = TRUE)) {
      as.character(utils::packageVersion(name))
    } else {
      NA_character_
    }
  }
  list(
    language = jsonlite::unbox("R"),
    r_version = jsonlite::unbox(paste(R.version$major, R.version$minor, sep = ".")),
    r_version_string = jsonlite::unbox(R.version.string),
    packages = list(
      jsonlite = jsonlite::unbox(pkg_ver("jsonlite")),
      sandwich = jsonlite::unbox(pkg_ver("sandwich")),
      logistf = jsonlite::unbox(pkg_ver("logistf")),
      mice = jsonlite::unbox(pkg_ver("mice")),
      stats = jsonlite::unbox(as.character(getRversion()))
    ),
    engine = jsonlite::unbox("rf_binary_analysis"),
    release = jsonlite::unbox("validated_core"),
    note = jsonlite::unbox("emit_r_script output is a candidate and is not validated by generation")
  )
}

cell <- function(value, unit, label) {
  list(
    value = if (length(value) == 1 && is.numeric(value) && is.finite(value)) jsonlite::unbox(value) else NA_real_,
    unit = jsonlite::unbox(unit),
    label = jsonlite::unbox(label)
  )
}

build_failed <- function(code) {
  diag <- list(reason = jsonlite::unbox(code), release = jsonlite::unbox("validated_core"))
  extra <- LOCAL_FAILED$extra
  if (is.list(extra)) {
    diag <- c(diag, extra)
  }
  list(
    primary = list(
      status = jsonlite::unbox("failed"),
      estimate = jsonlite::unbox(NA_real_),
      ci_lower = jsonlite::unbox(NA_real_),
      ci_upper = jsonlite::unbox(NA_real_),
      effect_measure = jsonlite::unbox(NA_character_),
      n = jsonlite::unbox(NA_integer_),
      events = jsonlite::unbox(NA_integer_),
      diagnostics = list(reason = jsonlite::unbox(code))
    ),
    result_cells = list(),
    software = software_info(),
    diagnostics = diag
  )
}

analyze <- function(cfg, dat) {
  LOCAL_FAILED$extra <- NULL
  prep <- check_and_prepare(dat, cfg)
  dat <- prep$dat
  strategy <- cfg$strategy
  measure <- cfg$measure
  if (identical(cfg$missing_data, "mice")) {
    return(analyze_mice(cfg, prep))
  }
  if (identical(strategy, "none") || identical(strategy, "multivariable")) {
    if (identical(cfg$primary_method, "firth_logistic")) {
      or <- firth_logistic_or(dat, cfg$outcome_var, cfg$exposure_var, cfg$covariates)
      ci_label <- "95% Firth profile-likelihood CI"
      primary_diag <- list(
        reason = NA_character_,
        strategy = jsonlite::unbox(strategy),
        estimator = jsonlite::unbox(or$estimator),
        variance_method = jsonlite::unbox(or$variance_method),
        doubly_robust = jsonlite::unbox(FALSE),
        method = jsonlite::unbox("firth_logistic"),
        log_or = jsonlite::unbox(or$coef),
        fit_converged = jsonlite::unbox(TRUE),
        profile_converged = jsonlite::unbox(TRUE),
        penalized_loglik = jsonlite::unbox(or$penalized_loglik),
        logistf_version = jsonlite::unbox(or$logistf_version)
      )
      extra_cells <- list(
        log_or = cell(or$coef, "log_odds_ratio", "Firth log odds ratio"),
        penalized_loglik = cell(or$penalized_loglik, "penalized_log_likelihood", "Firth penalized log-likelihood")
      )
      extra_diag <- list(
        log_or_coef = jsonlite::unbox(or$coef),
        penalized_loglik = jsonlite::unbox(or$penalized_loglik),
        fit_converged = jsonlite::unbox(TRUE),
        profile_converged = jsonlite::unbox(TRUE),
        logistf_version = jsonlite::unbox(or$logistf_version),
        r_version = jsonlite::unbox(paste(R.version$major, R.version$minor, sep = ".")),
        primary_method = jsonlite::unbox("firth_logistic")
      )
    } else {
      or <- logistic_or(dat, cfg$outcome_var, cfg$exposure_var, cfg$covariates, cfg$variance)
      ci_label <- "95% CI"
      primary_diag <- list(
        reason = NA_character_,
        strategy = jsonlite::unbox(strategy),
        estimator = jsonlite::unbox(or$estimator),
        variance_method = jsonlite::unbox(or$variance_method),
        doubly_robust = jsonlite::unbox(FALSE)
      )
      extra_cells <- list()
      extra_diag <- list(
        log_or_coef = jsonlite::unbox(or$coef),
        log_or_se = jsonlite::unbox(or$se)
      )
    }
    primary <- list(
      status = jsonlite::unbox("ok"),
      estimate = jsonlite::unbox(or$estimate),
      ci_lower = jsonlite::unbox(or$ci_lower),
      ci_upper = jsonlite::unbox(or$ci_upper),
      effect_measure = jsonlite::unbox("OR"),
      n = jsonlite::unbox(prep$n_analyzed),
      events = jsonlite::unbox(prep$events),
      diagnostics = primary_diag
    )
    result_cells <- list(
      primary_estimate = cell(or$estimate, unit_for("OR"), label_for(strategy, "OR")),
      primary_ci_lower = cell(or$ci_lower, unit_for("OR"), paste(ci_label, "lower")),
      primary_ci_upper = cell(or$ci_upper, unit_for("OR"), paste(ci_label, "upper")),
      n_total = cell(prep$n_original, "count", "original rows"),
      n_analyzed = cell(prep$n_analyzed, "count", "analyzed rows"),
      events = cell(prep$events, "count", "events")
    )
    if (length(extra_cells) > 0) {
      for (nm in names(extra_cells)) {
        result_cells[[nm]] <- extra_cells[[nm]]
      }
    }
    diagnostics <- list(
      n_original = jsonlite::unbox(prep$n_original),
      n_analyzed = jsonlite::unbox(prep$n_analyzed),
      n_excluded_missing = jsonlite::unbox(prep$n_excluded),
      n_exposed = jsonlite::unbox(prep$n_exposed),
      n_unexposed = jsonlite::unbox(prep$n_unexposed),
      events_exposed = jsonlite::unbox(prep$events_exposed),
      events_unexposed = jsonlite::unbox(prep$events_unexposed),
      covariates = as.list(cfg$covariates),
      missing_data = jsonlite::unbox(cfg$missing_data),
      target = jsonlite::unbox("conditional"),
      variance_method = jsonlite::unbox(or$variance_method),
      estimator = jsonlite::unbox(or$estimator),
      doubly_robust = jsonlite::unbox(FALSE)
    )
    if (length(extra_diag) > 0) {
      for (nm in names(extra_diag)) {
        diagnostics[[nm]] <- extra_diag[[nm]]
      }
    }
    return(list(primary = primary, result_cells = result_cells, software = software_info(), diagnostics = diagnostics))
  }

  pt <- point_only(dat, cfg)
  boot <- bootstrap_refit(dat, cfg)
  fixed <- bootstrap_fixed_row_weights(dat, cfg, pt)
  if (isTRUE(cfg$test_mode) && boot$ci_lower == boot$ci_upper && boot$width == 0) {
    # degenerate CI still honest; do not invent width
  }
  primary <- list(
    status = jsonlite::unbox("ok"),
    estimate = jsonlite::unbox(pt$estimate),
    ci_lower = jsonlite::unbox(boot$ci_lower),
    ci_upper = jsonlite::unbox(boot$ci_upper),
    effect_measure = jsonlite::unbox(measure),
    n = jsonlite::unbox(prep$n_analyzed),
    events = jsonlite::unbox(prep$events),
    diagnostics = list(
      reason = NA_character_,
      strategy = jsonlite::unbox(strategy),
      estimator = jsonlite::unbox(pt$estimator),
      variance_method = jsonlite::unbox(boot$variance_method),
      doubly_robust = jsonlite::unbox(isTRUE(pt$doubly_robust)),
      predicted_both_exposures = jsonlite::unbox(isTRUE(pt$predicted_both_exposures)),
      refit_nuisance = jsonlite::unbox(TRUE)
    )
  )
  result_cells <- list(
    primary_estimate = cell(pt$estimate, unit_for(measure), label_for(strategy, measure)),
    primary_ci_lower = cell(boot$ci_lower, unit_for(measure), "95% percentile bootstrap CI lower"),
    primary_ci_upper = cell(boot$ci_upper, unit_for(measure), "95% percentile bootstrap CI upper"),
    n_total = cell(prep$n_original, "count", "original rows"),
    n_analyzed = cell(prep$n_analyzed, "count", "analyzed rows"),
    events = cell(prep$events, "count", "events"),
    risk_exposed = cell(pt$r1, "risk", "marginal risk exposed"),
    risk_unexposed = cell(pt$r0, "risk", "marginal risk unexposed")
  )
  diagnostics <- list(
    n_original = jsonlite::unbox(prep$n_original),
    n_analyzed = jsonlite::unbox(prep$n_analyzed),
    n_excluded_missing = jsonlite::unbox(prep$n_excluded),
    n_exposed = jsonlite::unbox(prep$n_exposed),
    n_unexposed = jsonlite::unbox(prep$n_unexposed),
    events_exposed = jsonlite::unbox(prep$events_exposed),
    events_unexposed = jsonlite::unbox(prep$events_unexposed),
    covariates = as.list(cfg$covariates),
    missing_data = jsonlite::unbox(cfg$missing_data),
    target = jsonlite::unbox(cfg$target),
    estimator = jsonlite::unbox(pt$estimator),
    doubly_robust = jsonlite::unbox(isTRUE(pt$doubly_robust)),
    predicted_both_exposures = jsonlite::unbox(isTRUE(pt$predicted_both_exposures)),
    risk_exposed = jsonlite::unbox(pt$r1),
    risk_unexposed = jsonlite::unbox(pt$r0),
    bootstrap = list(
      method = jsonlite::unbox("iid_percentile"),
      refit_nuisance = jsonlite::unbox(TRUE),
      reps_requested = jsonlite::unbox(boot$n_requested),
      reps_valid = jsonlite::unbox(boot$n_valid),
      attempted = jsonlite::unbox(boot$n_attempted),
      success = jsonlite::unbox(boot$n_success),
      failure = jsonlite::unbox(boot$n_failure),
      seed = jsonlite::unbox(boot$seed),
      test_mode = jsonlite::unbox(isTRUE(cfg$test_mode)),
      width = jsonlite::unbox(boot$width)
    )
  )
  if (!is.null(pt$balance)) {
    diagnostics$balance <- pt$balance
  }
  if (length(prep$categorical_levels) > 0) {
    diagnostics$categorical_levels <- prep$categorical_levels
  }
  if (!is.null(pt$ps_min)) {
    diagnostics$positivity <- list(
      ps_min = jsonlite::unbox(pt$ps_min),
      ps_max = jsonlite::unbox(pt$ps_max),
      positivity_warning = jsonlite::unbox(isTRUE(pt$positivity_warning)),
      truncation = jsonlite::unbox("none")
    )
    diagnostics$ess <- list(
      overall = jsonlite::unbox(pt$ess_overall),
      exposed = jsonlite::unbox(pt$ess_exposed),
      unexposed = jsonlite::unbox(pt$ess_unexposed)
    )
    if (is.finite(pt$ess_exposed) && pt$ess_exposed < 2) {
      failed("insufficient_ess")
    }
    if (is.finite(pt$ess_unexposed) && pt$ess_unexposed < 2) {
      failed("insufficient_ess")
    }
  }
  if (isTRUE(pt$augmentation_applied)) {
    diagnostics$aipw <- list(
      augmentation_applied = jsonlite::unbox(TRUE),
      not_iptw_exposure_only_glm = jsonlite::unbox(TRUE),
      augmentation_mean_abs = jsonlite::unbox(pt$augmentation_mean_abs)
    )
  }
  if (identical(strategy, "iptw")) {
    diagnostics$weighting <- list(
      formula = jsonlite::unbox(if (isTRUE(cfg$stabilized)) "stabilized_ate_ps" else "unstabilized_ate_ps"),
      stabilized = jsonlite::unbox(isTRUE(cfg$stabilized)),
      truncation = jsonlite::unbox("none")
    )
  }
  if (identical(strategy, "overlap")) {
    diagnostics$weighting <- list(
      formula = jsonlite::unbox("overlap_li_morgan_zaslavsky"),
      truncation = jsonlite::unbox("none")
    )
    diagnostics$not_ate <- jsonlite::unbox(TRUE)
  }
  if (!is.null(fixed)) {
    diagnostics$bootstrap$fixed_weight <- list(
      ci_lower = jsonlite::unbox(fixed$ci_lower),
      ci_upper = jsonlite::unbox(fixed$ci_upper),
      width = jsonlite::unbox(fixed$width),
      refit_nuisance = jsonlite::unbox(FALSE),
      n_valid = jsonlite::unbox(fixed$n_valid)
    )
  }
  list(primary = primary, result_cells = result_cells, software = software_info(), diagnostics = diagnostics)
}

normalize_cfg <- function(raw) {
  exposure <- require_ident(scalar_chr(raw$exposure_var, "exposed"), "invalid_identifier")
  outcome <- require_ident(scalar_chr(raw$outcome_var, "event"), "invalid_identifier")
  covs <- as_chr(raw$covariates)
  categorical_covariates <- as_chr(raw$categorical_covariates)
  for (nm in covs) {
    require_ident(nm, "invalid_identifier")
  }
  if (any(duplicated(covs))) {
    failed("duplicate_covariates")
  }
  if (exposure %in% covs || outcome %in% covs || identical(exposure, outcome)) {
    failed("overlapping_roles")
  }
  strategy <- scalar_chr(raw$strategy)
  for (nm in categorical_covariates) {
    require_ident(nm, "invalid_identifier")
  }
  if (anyDuplicated(categorical_covariates)) {
    failed("duplicate_categorical_covariates")
  }
  if (!all(categorical_covariates %in% covs)) {
    failed("categorical_covariates_not_in_covariates")
  }
  if (length(categorical_covariates) > 0 && !identical(strategy, "gcomp")) {
    failed("categorical_covariates_only_for_gcomp")
  }
  measure <- scalar_chr(raw$measure)
  missing_data <- scalar_chr(raw$missing_data, "error")
  target <- scalar_chr(raw$target, "ATE")
  primary_method <- scalar_chr(raw$primary_method, "logistic")
  id_var <- raw$id_var
  if (is.null(id_var) || (is.atomic(id_var) && is.na(id_var)) || identical(id_var, "")) {
    id_var <- NULL
  } else {
    id_var <- require_ident(scalar_chr(id_var), "invalid_identifier")
  }
  imputation_method <- scalar_chr(raw$imputation_method, NA_character_)
  imputation_m <- scalar_int(raw$imputation_m, NA_integer_)
  imputation_maxit <- scalar_int(raw$imputation_maxit, NA_integer_)
  imputation_seed <- scalar_int(raw$imputation_seed, NA_integer_)
  list(
    exposure_var = exposure,
    outcome_var = outcome,
    covariates = covs,
    categorical_covariates = categorical_covariates,
    strategy = strategy,
    measure = measure,
    missing_data = missing_data,
    target = target,
    stabilized = scalar_lgl(raw$stabilized, TRUE),
    variance = scalar_chr(raw$variance, "glm_wald"),
    bootstrap_reps = scalar_int(raw$bootstrap_reps, 2000L),
    bootstrap_seed = scalar_int(raw$bootstrap_seed, 20260911L),
    test_mode = scalar_lgl(raw$test_mode, FALSE),
    id_var = id_var,
    primary_method = primary_method,
    imputation_method = imputation_method,
    imputation_m = imputation_m,
    imputation_maxit = imputation_maxit,
    imputation_seed = imputation_seed
  )
}

write_atomic <- function(obj, path) {
  tmp <- paste0(path, ".tmp")
  jsonlite::write_json(obj, tmp, auto_unbox = TRUE, na = "null", pretty = TRUE, digits = 12, null = "null")
  renamed <- file.rename(tmp, path)
  if (!isTRUE(renamed)) {
    file.copy(tmp, path, overwrite = TRUE)
    unlink(tmp)
  }
}

main <- function() {
  add_local_lib()
  args <- commandArgs(trailingOnly = TRUE)
  data_path <- if (length(args) >= 1 && nzchar(args[[1]])) args[[1]] else "data.csv"
  output_path <- if (length(args) >= 2 && nzchar(args[[2]])) args[[2]] else "result.json"
  config_path <- if (length(args) >= 3 && nzchar(args[[3]])) args[[3]] else "config.json"
  if (!requireNamespace("jsonlite", quietly = TRUE)) {
    writeLines(
      paste0(
        '{"primary":{"status":"failed","estimate":null,"ci_lower":null,"ci_upper":null,',
        '"effect_measure":null,"n":null,"events":null,"diagnostics":{"reason":"missing_r_package_jsonlite"}},',
        '"result_cells":{},"software":{},"diagnostics":{"reason":"missing_r_package_jsonlite"}}'
      ),
      output_path
    )
    return(invisible(NULL))
  }
  out <- tryCatch(
    {
      if (file.exists(config_path)) {
        raw <- read_config(config_path)
      } else if (exists("EMBEDDED_CONFIG_JSON", inherits = TRUE) && nzchar(EMBEDDED_CONFIG_JSON)) {
        raw <- jsonlite::fromJSON(EMBEDDED_CONFIG_JSON, simplifyVector = FALSE)
      } else {
        failed("config_parse_failed")
      }
      cfg <- normalize_cfg(raw)
      dat <- read_data(data_path)
      analyze(cfg, dat)
    },
    error = function(e) {
      code <- LOCAL_FAILED$code
      if (is.null(code) || !nzchar(code)) {
        msg <- conditionMessage(e)
        if (grepl("^[a-z0-9_]+$", msg, perl = TRUE)) {
          code <- msg
        } else {
          code <- "r_error"
        }
      }
      build_failed(code)
    }
  )
  write_atomic(out, output_path)
}

# emit_r_script may replace this with sanitized JSON (parsed, not sourced as R).
EMBEDDED_CONFIG_JSON <- ""

if (identical(environment(), globalenv()) && !interactive()) {
  main()
}
