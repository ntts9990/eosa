# Regenerate the synthetic reference fixtures in
# fixtures/conformance/statistics-gtheory-v1.
#
# This script is an optional cross-check path. No product runtime, test, or
# install step calls it. It requires R 4.5.2, lme4 2.0.1, and jsonlite 2.0.0.
# lme4 is GPL-licensed. It runs only in this separate process, and only its
# numbers are stored in the fixture files.
#
# Example (from the repository root, with Docker):
#   docker run --rm -v "$PWD":/work -w /work rocker/r-ver:4.5.2 bash -c \
#     'Rscript -e "install.packages(c(\"lme4\", \"jsonlite\"))" &&
#      Rscript scripts/statistics-gtheory-r-reference.R'
# The rocker/r-ver:4.5.2 image installs packages from a dated CRAN snapshot.
#
# All data are synthetic. The script draws them from a fixed seed.
suppressPackageStartupMessages(library(lme4))
suppressPackageStartupMessages(library(jsonlite))
stopifnot(as.character(getRversion()) == "4.5.2")
stopifnot(as.character(packageVersion("lme4")) == "2.0.1")
stopifnot(as.character(packageVersion("jsonlite")) == "2.0.0")

args <- commandArgs(trailingOnly = TRUE)
out_dir <- if (length(args) > 0) args[[1]] else "fixtures/conformance/statistics-gtheory-v1"
dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)

RNGkind("Mersenne-Twister", "Inversion", "Rejection")
set.seed(20261218)

# Shortest decimal text that parses back to the same double.
number <- function(x) {
  stopifnot(is.numeric(x), length(x) == 1, is.finite(x))
  if (x == 0) return("0")
  for (digits in 15:17) {
    text <- sprintf(paste0("%.", digits, "g"), x)
    if (as.numeric(text) == x) return(text)
  }
  stop("no round-trip text")
}
verbatim <- function(text) structure(text, class = "json")
json_number <- function(x) verbatim(number(x))
json_numbers <- function(x) verbatim(paste0("[", paste(vapply(x, number, ""), collapse = ", "), "]"))

long_form <- function(scores) {
  data.frame(
    case = factor(rep(seq_len(nrow(scores)), times = ncol(scores))),
    repeat_index = factor(rep(seq_len(ncol(scores)), each = nrow(scores))),
    y = as.vector(scores)
  )
}

coefficients <- function(case, error_relative, error_absolute, repeats) {
  relative_den <- case + error_relative / repeats
  absolute_den <- case + error_absolute / repeats
  list(
    relative = if (relative_den > 0) json_number(case / relative_den) else NULL,
    absolute = if (absolute_den > 0) json_number(case / absolute_den) else NULL
  )
}

anova_reference <- function(scores, design) {
  n <- nrow(scores)
  k <- ncol(scores)
  data <- long_form(scores)
  if (design == "case_x_repeat") {
    table <- anova(lm(y ~ case + repeat_index, data = data))
    ms <- table[["Mean Sq"]]
    components <- c(
      case = (ms[[1]] - ms[[3]]) / k,
      `repeat` = (ms[[2]] - ms[[3]]) / n,
      residual = ms[[3]]
    )
    sources <- c("case", "repeat", "residual")
  } else {
    table <- anova(lm(y ~ case, data = data))
    ms <- table[["Mean Sq"]]
    components <- c(case = (ms[[1]] - ms[[2]]) / k, residual = ms[[2]])
    sources <- c("case", "residual")
  }
  truncated <- pmax(components, 0)
  absolute_error <- sum(truncated[names(truncated) != "case"])
  list(
    mean_squares = setNames(lapply(seq_along(sources), function(i) list(
      df = as.integer(table[["Df"]][[i]]),
      sum_of_squares = json_number(table[["Sum Sq"]][[i]]),
      mean_square = json_number(ms[[i]])
    )), sources),
    components = lapply(as.list(components), json_number),
    coefficients = coefficients(truncated[["case"]], truncated[["residual"]], absolute_error, k),
    negative = names(components)[components < 0]
  )
}

# Tight optimizer stopping rules. With the lme4 defaults the REML estimates
# stop about 5e-6 from the exact optimum on these data.
lme4_control <- lmerControl(
  optimizer = "nloptwrap",
  optCtrl = list(ftol_abs = 1e-15, ftol_rel = 1e-15, xtol_abs = 1e-12, xtol_rel = 1e-12, maxeval = 100000)
)

lme4_reference <- function(scores, design) {
  data <- long_form(scores)
  messages <- character()
  model <- withCallingHandlers(
    if (design == "case_x_repeat") {
      lmer(y ~ 1 + (1 | case) + (1 | repeat_index), data = data, REML = TRUE, control = lme4_control)
    } else {
      lmer(y ~ 1 + (1 | case), data = data, REML = TRUE, control = lme4_control)
    },
    message = function(m) {
      messages <<- c(messages, conditionMessage(m))
      invokeRestart("muffleMessage")
    },
    warning = function(w) {
      messages <<- c(messages, conditionMessage(w))
      invokeRestart("muffleWarning")
    }
  )
  variance <- as.data.frame(VarCorr(model))
  value <- setNames(variance$vcov, variance$grp)
  components <- if (design == "case_x_repeat") {
    c(case = value[["case"]], `repeat` = value[["repeat_index"]], residual = value[["Residual"]])
  } else {
    c(case = value[["case"]], residual = value[["Residual"]])
  }
  list(
    singular = isSingular(model),
    messages = I(messages),
    components = lapply(as.list(components), json_number)
  )
}

design_reference <- function(scores, design) {
  anova_part <- anova_reference(scores, design)
  lme4_part <- lme4_reference(scores, design)
  # REML equals the ANOVA estimate for a balanced design only when every
  # ANOVA estimate is positive and lme4 reports an interior fit.
  comparable <- length(anova_part$negative) == 0 && !lme4_part$singular &&
    length(lme4_part$messages) == 0
  list(
    anova = anova_part[c("mean_squares", "components", "coefficients")],
    negative_components = I(anova_part$negative),
    lme4 = lme4_part,
    lme4_comparable = comparable
  )
}

dataset <- function(name, description, scores) {
  list(
    name = name,
    description = description,
    cases = nrow(scores),
    repeats = ncol(scores),
    scores = lapply(seq_len(nrow(scores)), function(i) json_numbers(scores[i, ])),
    designs = list(
      case_x_repeat = design_reference(scores, "case_x_repeat"),
      repeat_within_case = design_reference(scores, "repeat_within_case")
    )
  )
}

gaussian_scores <- function(n, k, mean, case_sd, repeat_sd, residual_sd) {
  case <- rnorm(n, 0, case_sd)
  repeat_effect <- rnorm(k, 0, repeat_sd)
  noise <- matrix(rnorm(n * k, 0, residual_sd), n, k)
  round(mean + outer(case, repeat_effect, "+") + noise, 4)
}

binary_scores <- function(n, k, logit_case_sd, logit_repeat_sd) {
  case <- rnorm(n, 0.4, logit_case_sd)
  repeat_effect <- rnorm(k, 0, logit_repeat_sd)
  probability <- plogis(outer(case, repeat_effect, "+"))
  matrix(rbinom(n * k, 1, probability), n, k)
}

# Remove the case means so that the case mean square is zero and the case
# component estimate is negative.
flatten_cases <- function(scores) {
  round(scores - rowMeans(scores) + mean(scores), 4)
}

# Remove the repeat means so that the repeat mean square is zero.
flatten_repeats <- function(scores) {
  round(sweep(scores, 2, colMeans(scores)) + mean(scores), 4)
}

datasets <- list(
  dataset("gaussian-12x3", "Continuous scores, 12 cases, 3 repeats.",
          gaussian_scores(12, 3, 0.6, 0.8, 0.3, 0.5)),
  dataset("gaussian-40x5", "Continuous scores, 40 cases, 5 repeats.",
          gaussian_scores(40, 5, 0.5, 0.6, 0.25, 0.4)),
  dataset("gaussian-100x2", "Continuous scores, 100 cases, 2 repeats.",
          gaussian_scores(100, 2, 0.5, 0.5, 0.2, 0.5)),
  dataset("binary-12x3", "Pass/fail scores, 12 cases, 3 repeats.",
          binary_scores(12, 3, 1.5, 0.5)),
  dataset("binary-40x5", "Pass/fail scores, 40 cases, 5 repeats.",
          binary_scores(40, 5, 1.5, 0.5)),
  dataset("binary-100x4", "Pass/fail scores, 100 cases, 4 repeats.",
          binary_scores(100, 4, 2.0, 0.4)),
  dataset("negative-case-12x3", "Case means are equal, so the case estimate is negative.",
          flatten_cases(gaussian_scores(12, 3, 0.5, 0.8, 0.3, 0.5))),
  dataset("negative-repeat-20x4", "Repeat means are equal, so the repeat estimate is negative.",
          flatten_repeats(gaussian_scores(20, 4, 0.5, 0.8, 0.3, 0.5)))
)

# Holm families. Each family keeps its input order.
holm_family <- function(name, p_values) {
  list(
    name = name,
    p_values = json_numbers(p_values),
    adjusted = json_numbers(p.adjust(p_values, method = "holm"))
  )
}
holm <- list(
  holm_family("single", c(0.04)),
  holm_family("documented", c(0.01, 0.03, 0.03, 1)),
  holm_family("ties-and-cap", c(0.02, 0.4, 0.02, 0.3, 0.6)),
  holm_family("all-one", c(1, 1, 1)),
  holm_family("zero-and-tiny", c(0.049, 0, 2.5e-7, 1e-12, 0.5)),
  holm_family("monotone-step", c(0.011, 0.012, 0.013, 0.05, 0.051)),
  holm_family("uniform-10", runif(10)),
  holm_family("small-uniform-12", runif(12) / 40)
)

reference <- list(
  r = R.version.string,
  lme4 = as.character(packageVersion("lme4")),
  jsonlite = as.character(packageVersion("jsonlite")),
  seed = 20261218L,
  script = "scripts/statistics-gtheory-r-reference.R"
)

write_fixture <- function(value, file) {
  text <- toJSON(value, auto_unbox = TRUE, pretty = 2, json_verbatim = TRUE, null = "null")
  writeLines(text, file.path(out_dir, file), useBytes = TRUE)
}

write_fixture(list(
  schema = "eosa.case_repeat_gtheory_fixture.v1",
  reference = reference,
  data = "Synthetic. Drawn in this script from the fixed seed.",
  tolerance = list(
    anova = list(relative = json_number(1e-10), absolute = json_number(1e-12)),
    lme4 = list(absolute = json_number(1e-7))
  ),
  datasets = datasets
), "case-repeat-v1.json")

write_fixture(list(
  schema = "eosa.holm_fixture.v1",
  reference = reference,
  method = "stats::p.adjust(method = \"holm\")",
  tolerance = "exact",
  families = holm
), "holm-v1.json")

cat("wrote", file.path(out_dir, "case-repeat-v1.json"), "\n")
cat("wrote", file.path(out_dir, "holm-v1.json"), "\n")
