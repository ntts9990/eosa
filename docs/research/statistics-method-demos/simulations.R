suppressPackageStartupMessages({library(qgraph); library(psych); library(lme4); library(MASS)})
set.seed(20261218)
## A. 6 rubric dimensions, true sparse GGM, ordinal 1-5
p <- 6; K <- diag(p)
pc <- matrix(0,p,p); pc[1,2]<-pc[2,3]<-pc[4,5]<-pc[5,6]<-0.35; pc[3,4]<-0.2; pc <- pc+t(pc)
K <- -pc; diag(K) <- 1; Sig <- cov2cor(solve(K)); truth <- pc[upper.tri(pc)] != 0
cuts <- c(-Inf, -1.2, -0.4, 0.4, 1.2, Inf)
res <- NULL
for (n in c(12, 40, 100, 200, 500)) for (method in c("pearson","polychoric")) {
  sens <- fpr <- empty <- fail <- c()
  for (rep in 1:200) {
    Z <- mvrnorm(n, rep(0,p), Sig); X <- apply(Z, 2, function(z) as.integer(cut(z, cuts)))
    S <- tryCatch(if (method=="pearson") cor(X) else suppressWarnings(polychoric(X, progress=FALSE)$rho), error=function(e) NULL)
    if (is.null(S) || any(!is.finite(S)) || any(apply(X,2,sd)==0)) { fail <- c(fail,1); next }
    g <- tryCatch(suppressWarnings(EBICglasso(S, n=n, verbose=FALSE)), error=function(e) NULL)
    if (is.null(g)) { fail <- c(fail,1); next }
    est <- g[upper.tri(g)] != 0; fail <- c(fail,0)
    sens <- c(sens, mean(est[truth])); fpr <- c(fpr, mean(est[!truth])); empty <- c(empty, all(!est))
  }
  res <- rbind(res, data.frame(n=n, method=method, sensitivity=round(mean(sens),2), false_pos_rate=round(mean(fpr),2), empty_network=round(mean(empty),2), fit_failure=round(mean(fail),2)))
}
cat("== A. EBICglasso recovery, 6 ordinal dimensions, 5 true edges (.35,.35,.35,.35,.20), 200 reps ==\n"); print(res, row.names=FALSE)

## B. G-theory (r:p) x j : case p, judge j, run r nested in case
vc <- c(case=0.50, judge=0.10, case_judge=0.10, run_in_case=0.20, resid=0.30)
G_true <- function(nj, nr) vc["case"]/(vc["case"] + vc["case_judge"]/nj + vc["run_in_case"]/nr + vc["resid"]/(nj*nr))
out <- NULL
for (nc in c(12, 40, 100)) for (nj in c(2, 3, 5)) {
  nr <- 3; sj <- gt <- sing <- c()
  for (rep in 1:100) {
    d <- expand.grid(run=1:nr, judge=1:nj, case=1:nc)
    ce <- rnorm(nc, 0, sqrt(vc["case"])); je <- rnorm(nj, 0, sqrt(vc["judge"]))
    cj <- matrix(rnorm(nc*nj, 0, sqrt(vc["case_judge"])), nc, nj); rc <- matrix(rnorm(nc*nr, 0, sqrt(vc["run_in_case"])), nc, nr)
    d$y <- ce[d$case] + je[d$judge] + cj[cbind(d$case,d$judge)] + rc[cbind(d$case,d$run)] + rnorm(nrow(d), 0, sqrt(vc["resid"]))
    d$case <- factor(d$case); d$judge <- factor(d$judge); d$cr <- interaction(d$case, d$run)
    m <- suppressMessages(lmer(y ~ 1 + (1|case) + (1|judge) + (1|case:judge) + (1|cr), data=d))
    v <- as.data.frame(VarCorr(m)); g <- setNames(v$vcov, v$grp)
    sing <- c(sing, isSingular(m)); sj <- c(sj, g["judge"])
    gt <- c(gt, g["case"]/(g["case"] + g["case:judge"]/nj + g["cr"]/nr + g["Residual"]/(nj*nr)))
  }
  q <- function(x) paste0(format(round(quantile(x,.5),2),nsmall=2)," [",format(round(quantile(x,.1),2),nsmall=2),",",format(round(quantile(x,.9),2),nsmall=2),"]")
  out <- rbind(out, data.frame(cases=nc, judges=nj, runs=nr, judge_var_true=vc["judge"], judge_var_est_med_10_90=q(sj), singular_rate=round(mean(sing),2), G_rel_true=round(G_true(nj,nr),3), G_rel_est_med_10_90=q(gt)))
}
cat("\n== B. G-theory (r:p) x j via lme4 crossed random effects, 100 reps ==\n"); print(out, row.names=FALSE)
