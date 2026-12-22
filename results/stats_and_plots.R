#!/usr/bin/env Rscript
# stats_and_plots.R -- stratified cluster bootstrap, pairwise tests, plots, tables.
# Usage: Rscript results/stats_and_plots.R --input-dir DIR --output-dir DIR [--lang de|en]
args <- commandArgs(trailingOnly = TRUE)
get_arg <- function(name, default = NULL) {
  i <- match(paste0("--", name), args)
  if (is.na(i) || i == length(args)) return(default)
  args[i + 1]
}
input_dir <- get_arg("input-dir", "results/raw_runs")
output_dir <- get_arg("output-dir", "results/stats")
lang <- get_arg("lang", "de")
if (!lang %in% c("de", "en")) stop("--lang must be de or en")
suppressPackageStartupMessages({ library(ggplot2); library(svglite); library(jsonlite) })
set.seed(20261222)
B <- 10000; PERMS <- 10000
classes <- c("1->1", "2->1", "2->1 (90°)", "4->1")
L <- if (lang == "de") list(pass="Bestandener Anteil", cls="Klasse", run="Lauf", cost="Kosten pro Bogen (USD)", lat="Latenz (ms)", iir="Tinten-Inklusions-Recall", nbr="Nachbar-Bleed-Rate", err="Fehlerkategorie", n="Anzahl") else list(pass="Pass rate", cls="Class", run="Run", cost="Cost per sheet (USD)", lat="Latency (ms)", iir="Ink inclusion recall", nbr="Neighbor bleed rate", err="Error category", n="Count")
dir.create(output_dir, showWarnings = FALSE, recursive = TRUE)
dir.create(file.path(output_dir, "tables"), showWarnings = FALSE, recursive = TRUE)
files <- list.files(input_dir, pattern = "^per_sheet_.*\\.jsonl$", full.names = TRUE)
if (!length(files)) stop("no per_sheet_*.jsonl files in ", input_dir)
rows <- do.call(rbind, lapply(files, function(f) {
  lines <- readLines(f, warn = FALSE); lines <- lines[nzchar(trimws(lines))]
  scalar <- c("run_id","family","split","werk_id","class","source_page","source_page_idx","abstained","missing_prediction_sheet","latency_ms","cost_usd","tokens_in","tokens_out","k_gt","k_pred","k_equal","em_split_sheet","em_split","kendall_tau","em_order","sheet_verified_pass","ink_inclusion_recall_mean","overcrop_flag_any","false_split_any","bclr_vs_gt_ocr_mean","bclr_vs_md_mean")
  do.call(rbind, lapply(lines, function(x) { r <- fromJSON(x, simplifyVector = TRUE); d <- lapply(scalar, function(k) if (k %in% names(r) && !is.null(r[[k]]) && !is.list(r[[k]])) r[[k]] else NA); names(d) <- scalar; as.data.frame(d, stringsAsFactors = FALSE) }))
}))
# flatten numeric columns that jsonlite may keep as lists
num_cols <- c("sheet_verified_pass","em_split","kendall_tau","em_order","ink_inclusion_recall_mean","bclr_vs_gt_ocr_mean","bclr_vs_md_mean","latency_ms","cost_usd","abstained","overcrop_flag_any","false_split_any","k_gt","k_pred")
for (cc in num_cols) if (cc %in% names(rows)) rows[[cc]] <- suppressWarnings(as.numeric(sapply(rows[[cc]], function(v) if (is.list(v)) v[[1]] else v)))
for (cc in c("run_id","family","werk_id","class")) if (cc %in% names(rows)) rows[[cc]] <- as.character(rows[[cc]])
metric_cols <- intersect(c("sheet_verified_pass","em_split","kendall_tau","em_order","ink_inclusion_recall_mean","bclr_vs_gt_ocr_mean","bclr_vs_md_mean"), names(rows))
micro <- function(d, m) if (m %in% names(d)) mean(d[[m]], na.rm = TRUE) else NA_real_
macro <- function(d, m) if (m %in% names(d) && "werk_id" %in% names(d)) mean(tapply(d[[m]], d$werk_id, mean, na.rm = TRUE)) else NA_real_
# Cluster bootstrap: resample works with replacement (stratified by class when class is fixed).
boot_one <- function(d, m) {
  if (!m %in% names(d) || !nrow(d)) return(list(micro=NA, macro=NA, lo=NA, hi=NA, n_works=0))
  works <- unique(d$werk_id); wm <- tapply(d[[m]], d$werk_id, mean, na.rm = TRUE); wm <- wm[is.finite(wm)]
  if (!length(wm)) return(list(micro=NA, macro=NA, lo=NA, hi=NA, n_works=0))
  samples <- replicate(B, mean(sample(wm, length(wm), replace = TRUE)))
  list(micro = micro(d, m), macro = macro(d, m), lo = quantile(samples, .025, names = FALSE), hi = quantile(samples, .975, names = FALSE), n_works = length(wm))
}
overall <- do.call(rbind, lapply(metric_cols, function(m) { r <- boot_one(rows, m); data.frame(metric=m, micro=r$micro, macro=r$macro, ci_low=r$lo, ci_high=r$hi, n_works=r$n_works, stringsAsFactors=FALSE) }))
by_class <- do.call(rbind, lapply(classes, function(cl) {
  d <- rows[rows$class == cl, , drop = FALSE]
  if (!nrow(d)) return(NULL)
  do.call(rbind, lapply(metric_cols, function(m) { r <- boot_one(d, m); data.frame(class=cl, metric=m, micro=r$micro, macro=r$macro, ci_low=r$lo, ci_high=r$hi, n_works=r$n_works, stringsAsFactors=FALSE) }))
}))
if (is.null(by_class)) by_class <- data.frame()
# Pairwise tests on paired (werk_id, source_page_idx) sheets
holm <- function(p) p.adjust(p, method = "holm")
pair_results <- list()
runs <- sort(unique(rows$run_id))
if (length(runs) >= 2) for (a in 1:(length(runs)-1)) for (b in (a+1):length(runs)) {
  da <- rows[rows$run_id == runs[a], ]; db <- rows[rows$run_id == runs[b], ]
  key <- paste(da$werk_id, da$source_page_idx, sep = "|"); keyb <- paste(db$werk_id, db$source_page_idx, sep = "|")
  common <- intersect(key, keyb); if (length(common) < 2) next
  xa <- da[match(common, key), ]; xb <- db[match(common, keyb), ]
  if ("sheet_verified_pass" %in% names(xa)) {
    b_n <- sum(xa$sheet_verified_pass == 1 & xb$sheet_verified_pass == 0, na.rm = TRUE)
    c_n <- sum(xa$sheet_verified_pass == 0 & xb$sheet_verified_pass == 1, na.rm = TRUE)
    p_mc <- if (b_n + c_n == 0) 1.0 else binom.test(min(b_n, c_n), b_n + c_n, p = 0.5)$p.value
    wd <- tapply(xa$sheet_verified_pass - xb$sheet_verified_pass, xa$werk_id, mean, na.rm = TRUE)
    obs <- abs(mean(wd, na.rm = TRUE)); perm <- replicate(PERMS, abs(mean(sample(wd, length(wd)) * sample(c(-1,1), length(wd), replace = TRUE), na.rm = TRUE)))
    p_perm <- (1 + sum(perm >= obs, na.rm = TRUE)) / (1 + PERMS)
    pair_results[[length(pair_results)+1]] <- data.frame(run_a=runs[a], run_b=runs[b], test="mcnemar_exact", b=b_n, c=c_n, p_raw=p_mc, p_holm=NA, stringsAsFactors=FALSE)
    pair_results[[length(pair_results)+1]] <- data.frame(run_a=runs[a], run_b=runs[b], test="cluster_permutation", b=NA, c=NA, p_raw=p_perm, p_holm=NA, stringsAsFactors=FALSE)
  }
  if ("kendall_tau" %in% names(xa) && sum(is.finite(xa$kendall_tau) & is.finite(xb$kendall_tau)) >= 2) {
    ok <- is.finite(xa$kendall_tau) & is.finite(xb$kendall_tau)
    p_w <- if (all(xa$kendall_tau[ok] == xb$kendall_tau[ok])) 1.0 else wilcox.test(xa$kendall_tau[ok], xb$kendall_tau[ok], paired=TRUE, exact=FALSE)$p.value
    pair_results[[length(pair_results)+1]] <- data.frame(run_a=runs[a], run_b=runs[b], test="paired_wilcoxon_kendall_tau", b=NA, c=NA, p_raw=p_w, p_holm=NA, stringsAsFactors=FALSE)
  }
}
pairs <- if (length(pair_results)) do.call(rbind, pair_results) else data.frame(run_a=character(), run_b=character(), test=character(), b=numeric(), c=numeric(), p_raw=numeric(), p_holm=numeric())
if (nrow(pairs)) for (tt in unique(pairs$test)) { sel <- pairs$test == tt; pairs$p_holm[sel] <- holm(pairs$p_raw[sel]) }
# Tables: Markdown + booktabs LaTeX
write_md <- function(df, path) { if (is.null(df) || !nrow(df)) return(invisible()); writeLines(c(paste("|", paste(names(df), collapse=" | "), "|"), paste("|", paste(rep("---", ncol(df)), collapse=" | "), "|"), apply(df, 1, function(r) paste("|", paste(r, collapse=" | "), "|"))), path) }
write_latex <- function(df, path, caption) {
  if (is.null(df) || !nrow(df)) return(invisible())
  lines <- c("\\begin{table}[htbp]", "\\centering", paste0("\\caption{", caption, "}"), "\\begin{tabular}{", paste(rep("l", ncol(df)), collapse=""), "}", "\\toprule", paste("\\textbf{", paste(names(df), collapse="} & \\textbf{"), "} \\\\", "\\midrule"), apply(df, 1, function(r) paste(paste(r, collapse=" & "), "\\\\")), "\\bottomrule", "\\end{tabular}", "\\end{table}")
  writeLines(lines, path)
}
write_md(overall, file.path(output_dir, "tables", "bootstrap_overall.md")); write_latex(overall, file.path(output_dir, "tables", "bootstrap_overall.tex"), "Cluster bootstrap (B=10000, seed 20261222), overall.")
write_md(by_class, file.path(output_dir, "tables", "bootstrap_by_class.md")); write_latex(by_class, file.path(output_dir, "tables", "bootstrap_by_class.tex"), "Cluster bootstrap by class.")
write_md(pairs, file.path(output_dir, "tables", "pairwise_tests.md")); write_latex(pairs, file.path(output_dir, "tables", "pairwise_tests.tex"), "Pairwise tests, Holm-Bonferroni adjusted.")
# Oracle ablations (e.g. f1_unpaper_oracle_ablation) are recorded, not hidden:
# read any summary_*.json next to the per-sheet files and flag run_ids.
oracle_ablations <- character()
for (sf in list.files(input_dir, pattern = "^summary_.*\\.json$", full.names = TRUE)) {
  tryCatch({ s <- fromJSON(sf, simplifyVector = FALSE)
             if (isTRUE(s$is_oracle_ablation) && !is.null(s$run_id)) oracle_ablations <- c(oracle_ablations, s$run_id) },
           error = function(e) NULL)
}
oracle_ablations <- sort(unique(oracle_ablations))
write_json(list(overall=overall, by_class=by_class, pairs=pairs, B=B, seed=20261222, lang=lang, n_sheets=nrow(rows), oracle_ablations=oracle_ablations), file.path(output_dir, "stats.json"), auto_unbox=TRUE, pretty=TRUE, digits=NA)
# Plots
save_plot <- function(p, name) { svglite(file.path(output_dir, paste0(name, ".svg")), width=8, height=5); print(p); dev.off(); ggsave(file.path(output_dir, paste0(name, ".png")), p, width=8, height=5, dpi=300) }
if ("class" %in% names(rows) && "sheet_verified_pass" %in% names(rows)) {
  p1 <- ggplot(rows, aes(x=class, y=sheet_verified_pass, fill=run_id)) + stat_summary(fun=mean, position=position_dodge(width=0.8), geom="bar", width=0.7) + labs(x=L$cls, y=L$pass, fill=L$run) + theme_minimal() + theme(axis.text.x=element_text(angle=20, hjust=1))
  save_plot(p1, "fig1_pass_rate_by_class")
} else save_plot(ggplot() + annotate("text", x=0.5, y=0.5, label="no data") + theme_minimal(), "fig1_pass_rate_by_class")
err_df <- data.frame(category=c("overcrop","false_split","abstained","missing_sheet"), count=c(if ("overcrop_flag_any" %in% names(rows)) sum(rows$overcrop_flag_any, na.rm=TRUE) else 0, if ("false_split_any" %in% names(rows)) sum(rows$false_split_any, na.rm=TRUE) else 0, if ("abstained" %in% names(rows)) sum(rows$abstained, na.rm=TRUE) else 0, if ("missing_prediction_sheet" %in% names(rows)) sum(rows$missing_prediction_sheet, na.rm=TRUE) else 0))
save_plot(ggplot(err_df, aes(x=category, y=count)) + geom_col() + labs(x=L$err, y=L$n) + theme_minimal(), "fig2_error_taxonomy")
if (all(c("ink_inclusion_recall_mean","bclr_vs_gt_ocr_mean") %in% names(rows))) {
  p3 <- ggplot(rows, aes(x=ink_inclusion_recall_mean, y=bclr_vs_gt_ocr_mean, colour=class)) + geom_point(alpha=0.6) + labs(x=L$iir, y="BCLR vs GT OCR") + theme_minimal()
} else p3 <- ggplot() + annotate("text", x=0.5, y=0.5, label="no ink data") + theme_minimal()
save_plot(p3, "fig3_asymmetric_crop_safety")
# fig4: guard constant cost (all F0/F1 runs have cost_usd == 0) so the
# figure is still produced instead of an empty/degenerate plot.
if (all(c("latency_ms","cost_usd","sheet_verified_pass") %in% names(rows)) &&
    length(unique(rows$cost_usd[!is.na(rows$cost_usd)])) > 1) {
  p4 <- ggplot(rows, aes(x=latency_ms, y=cost_usd, colour=sheet_verified_pass)) + geom_point(alpha=0.6) + labs(x=L$lat, y=L$cost) + theme_minimal()
} else if (all(c("latency_ms","sheet_verified_pass") %in% names(rows))) {
  p4 <- ggplot(rows, aes(x=latency_ms, y=sheet_verified_pass)) + geom_point(alpha=0.4) + labs(x=L$lat, y=L$pass) + theme_minimal()
} else p4 <- ggplot() + annotate("text", x=0.5, y=0.5, label="no cost/latency data") + theme_minimal()
save_plot(p4, "fig4_pareto_cost_latency")
cat("STATS_OK sheets=", nrow(rows), " files=", paste(basename(list.files(output_dir, recursive=TRUE)), collapse=","), "\n", sep="")
