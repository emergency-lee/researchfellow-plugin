#!/usr/bin/env Rscript
# Scoped install of jsonlite and sandwich. Default library is
# ~/.researchfellow/r-library. Pass an explicit target as the first argument.
# Never writes into the plugin tree.
args <- commandArgs(trailingOnly = TRUE)
lib <- if (length(args) >= 1 && nzchar(args[[1]])) {
  args[[1]]
} else {
  path.expand("~/.researchfellow/r-library")
}
dir.create(lib, recursive = TRUE, showWarnings = FALSE)
pkgs <- c("jsonlite", "sandwich")
install.packages(pkgs, lib = lib, repos = "https://cloud.r-project.org")
cat("installed", paste(pkgs, collapse = ", "), "into", lib, "\n")
