# Python simulations

This file holds the Python simulation script and its output.
Copy the script into a separate environment to run it. See [README](README.md) for the packages.

```python
import numpy as np, pandas as pd, warnings
from scipy import stats
from ppi_py import ppi_mean_ci, classical_mean_ci
from crowdkit.aggregation import DawidSkene, MajorityVote
warnings.filterwarnings("ignore")
rng = np.random.default_rng(20261218)
Phi = stats.norm.cdf

print("== C. CUPED/ANCOVA on paired binary differences, n=40 cases, 2000 reps ==")
def cuped_sim(n, interaction, reps=2000):
    se0, se1, cov0, cov1 = [], [], 0, 0
    for _ in range(reps):
        diff = rng.normal(0, 1, n)                      # latent case difficulty
        X = rng.binomial(3, Phi(0.3 - diff)) / 3       # pre-period: previous baseline pass rate over 3 repeats
        B = rng.binomial(1, Phi(0.3 - diff))
        C = rng.binomial(1, Phi(0.3 + 0.3 + interaction * diff - diff))
        D = C - B
        truth = np.mean(Phi(0.6 + interaction*diff - diff) - Phi(0.3 - diff))  # sample-average effect for these cases
        th = np.cov(D, X)[0,1] / np.var(X, ddof=1) if np.var(X) > 0 else 0.0
        Dadj = D - th * (X - X.mean())
        for est, arr, lst in ((D.mean(), D, se0), (Dadj.mean(), Dadj, se1)):
            lst.append(arr.std(ddof=1)/np.sqrt(n))
        cov0 += abs(D.mean()-truth) <= 1.96*se0[-1]; cov1 += abs(Dadj.mean()-truth) <= 1.96*se1[-1]
    return np.mean(se0), np.mean(se1), cov0/reps, cov1/reps
for inter in (0.0, 0.5):
    s0, s1, c0, c1 = cuped_sim(40, inter)
    print(f"  effect x difficulty interaction={inter}: SE plain={s0:.3f} cuped={s1:.3f} variance reduction={1-(s1/s0)**2:.1%}  coverage plain={c0:.3f} cuped={c1:.3f}")
# unpaired arms (different cases per arm) for contrast
reps=2000; se0=[]; se1=[]
for _ in range(reps):
    n=40; diff=rng.normal(0,1,2*n); X=rng.binomial(3,Phi(0.3-diff))/3; T=np.r_[np.zeros(n),np.ones(n)]
    Y=rng.binomial(1,Phi(0.3+0.3*T-diff))
    import numpy.linalg as la
    A=np.c_[np.ones(2*n),T]; b,res,_,_=la.lstsq(A,Y,rcond=None); r=Y-A@b; se0.append(np.sqrt(r@r/(2*n-2)*la.inv(A.T@A)[1,1]))
    A=np.c_[np.ones(2*n),T,X-X.mean()]; b,res,_,_=la.lstsq(A,Y,rcond=None); r=Y-A@b; se1.append(np.sqrt(r@r/(2*n-3)*la.inv(A.T@A)[1,1]))
print(f"  unpaired arms (40+40 different cases): SE plain={np.mean(se0):.3f} ANCOVA={np.mean(se1):.3f} variance reduction={1-(np.mean(se1)/np.mean(se0))**2:.1%}")

print("\n== D. Prediction-powered inference: judge on N=2000 unlabeled + n human labels, 500 reps, alpha=0.1 ==")
N=2000; p_true=0.6; sens, spec = 0.90, 0.80
rows=[]
for n in (50, 100, 200):
    w_c=w_p=cv_c=cv_p=cv_n=w_n=0
    for _ in range(500):
        Y = rng.binomial(1, p_true, n); Yu = rng.binomial(1, p_true, N)
        jl = np.where(Y==1, rng.binomial(1, sens, n), rng.binomial(1, 1-spec, n)).astype(float)
        ju = np.where(Yu==1, rng.binomial(1, sens, N), rng.binomial(1, 1-spec, N)).astype(float)
        lo,hi = classical_mean_ci(Y.astype(float), alpha=0.1); w_c += hi-lo; cv_c += lo<=p_true<=hi
        lo,hi = ppi_mean_ci(Y.astype(float), jl, ju, alpha=0.1); lo,hi=float(np.ravel(lo)[0]),float(np.ravel(hi)[0]); w_p += hi-lo; cv_p += lo<=p_true<=hi
        m=ju.mean(); se=np.sqrt(m*(1-m)/N); lo,hi=m-1.645*se,m+1.645*se; w_n += hi-lo; cv_n += lo<=p_true<=hi
    rows.append(dict(n_labeled=n, classical_width=round(w_c/500,3), classical_cov=round(cv_c/500,3), ppi_width=round(w_p/500,3), ppi_cov=round(cv_p/500,3), judge_only_width=round(w_n/500,3), judge_only_cov=round(cv_n/500,3)))
print(pd.DataFrame(rows).to_string(index=False)); print(f"  judge-only expected mean = {p_true*sens+(1-p_true)*(1-spec):.2f} vs true {p_true}")

print("\n== E. Judge ensemble: 5 binary judges, accuracy 0.80 each, shared-error probability rho, 1000 items ==")
rows=[]
for rho in (0.0, 0.3, 0.6, 0.9):
    n_items=1000; truth=rng.binomial(1,0.5,n_items)
    shared_err = rng.random(n_items) < 0.2   # one common error draw per item
    L=np.empty((n_items,5),int)
    for j in range(5):
        use_shared = rng.random(n_items) < rho
        own_err = rng.random(n_items) < 0.2
        err = np.where(use_shared, shared_err, own_err)
        L[:,j] = np.where(err, 1-truth, truth)
    single = (L[:,0]==truth).mean(); mv = ((L.sum(1)>=3).astype(int)==truth).mean()
    df = pd.DataFrame([(i,f"j{j}",int(L[i,j])) for i in range(n_items) for j in range(5)], columns=["task","worker","label"])
    ds = DawidSkene(n_iter=100).fit_predict(df); ds_acc=(ds.sort_index().values==truth).mean()
    r = np.corrcoef((L!=truth[:,None]).T)[np.triu_indices(5,1)].mean()
    rows.append(dict(rho=rho, mean_error_corr=round(r,2), single_judge_acc=round(single,3), majority_acc=round(mv,3), dawid_skene_acc=round(ds_acc,3)))
print(pd.DataFrame(rows).to_string(index=False))

print("\n== F. Combining 5 dependent p-values (equicorrelated z, one-sided), 20000 reps, alpha=0.05 ==")
def combos(p):
    k=p.shape[1]
    out={}
    out["bonferroni"]= (p.min(1)*k) <= 0.05
    out["fisher(indep.)"]= stats.chi2.sf(-2*np.log(p).sum(1), 2*k) <= 0.05
    out["stouffer(indep.)"]= stats.norm.sf(stats.norm.isf(p).sum(1)/np.sqrt(k)) <= 0.05
    T=np.mean(np.tan((0.5-p)*np.pi),1); out["cauchy(ACAT)"]= (0.5-np.arctan(T)/np.pi) <= 0.05
    e=0.5*p**-0.5; out["e-value mean (p->e, kappa=.5)"]= e.mean(1) >= 20
    return {k_:v.mean() for k_,v in out.items()}
rows=[]
for rho in (0.0,0.5,0.9):
    for mu,label in ((0.0,"null"),(1.5,"all shifted 1.5")):
        Sig=np.full((5,5),rho)+np.eye(5)*(1-rho); Z=rng.multivariate_normal(np.full(5,mu),Sig,20000); P=stats.norm.sf(Z)
        r=combos(P); r.update(rho=rho, scenario=label); rows.append(r)
print(pd.DataFrame(rows)[["rho","scenario","bonferroni","fisher(indep.)","stouffer(indep.)","cauchy(ACAT)","e-value mean (p->e, kappa=.5)"]].round(3).to_string(index=False))
```

Output:

```text
== C. CUPED/ANCOVA on paired binary differences, n=40 cases, 2000 reps ==
  effect x difficulty interaction=0.0: SE plain=0.088 cuped=0.087 variance reduction=2.5%  coverage plain=0.942 cuped=0.940
  effect x difficulty interaction=0.5: SE plain=0.095 cuped=0.092 variance reduction=5.1%  coverage plain=0.942 cuped=0.936
  unpaired arms (40+40 different cases): SE plain=0.108 ANCOVA=0.097 variance reduction=18.9%

== D. Prediction-powered inference: judge on N=2000 unlabeled + n human labels, 500 reps, alpha=0.1 ==
 n_labeled  classical_width  classical_cov  ppi_width  ppi_cov  judge_only_width  judge_only_cov
        50            0.226           0.90      0.158    0.878             0.036           0.434
       100            0.161           0.91      0.115    0.910             0.036           0.402
       200            0.114           0.91      0.084    0.896             0.036           0.398
  judge-only expected mean = 0.62 vs true 0.6

== E. Judge ensemble: 5 binary judges, accuracy 0.80 each, shared-error probability rho, 1000 items ==
 rho  mean_error_corr  single_judge_acc  majority_acc  dawid_skene_acc
 0.0            -0.00             0.783         0.944            0.944
 0.3             0.11             0.777         0.878            0.878
 0.6             0.37             0.783         0.832            0.832
 0.9             0.82             0.794         0.791            0.791

== F. Combining 5 dependent p-values (equicorrelated z, one-sided), 20000 reps, alpha=0.05 ==
 rho        scenario  bonferroni  fisher(indep.)  stouffer(indep.)  cauchy(ACAT)  e-value mean (p->e, kappa=.5)
 0.0            null       0.048           0.052             0.052         0.049                          0.000
 0.0 all shifted 1.5       0.682           0.937             0.956         0.802                          0.034
 0.5            null       0.038           0.124             0.169         0.058                          0.000
 0.5 all shifted 1.5       0.492           0.786             0.837         0.609                          0.042
 0.9            null       0.021           0.154             0.222         0.053                          0.001
 0.9 all shifted 1.5       0.319           0.710             0.788         0.478                          0.044
```
