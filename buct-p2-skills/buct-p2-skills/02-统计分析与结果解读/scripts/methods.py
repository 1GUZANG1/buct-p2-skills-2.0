"""Independent, paired and association estimates. No imputation."""
import itertools as it
import math as m
import random
import statistics as st
from collections import Counter
from statistics import mean, median, variance, stdev
try:
    import scipy
    from scipy import stats
except ImportError:
    stats = None

SEED = 1729
B = 1999

def q(x, p):
    a = sorted(x)
    i, f = divmod((len(a)-1)*p, 1)
    i = int(i)
    return a[i]*(1-f) + a[min(i+1,len(a)-1)]*f

def summary(x):
    n = len(x)
    d = dict(n=n)
    if n:
        a,b = q(x,.25),q(x,.75)
        d.update(min=min(x), q1=a, median=median(x), q3=b, max=max(x),
                 mean=mean(x), iqr=b-a, fences=[a-1.5*(b-a), b+1.5*(b-a)])
    if n>1:
        d.update(sd=stdev(x),variance=variance(x),se=stdev(x)/m.sqrt(n))
    if n>2 and d['sd']:
        d['skewness'] = n*sum(((v-d['mean'])/d['sd'])**3 for v in x)/((n-1)*(n-2))
    return d

def ttail(t,df):
    # Two-sided Student probability via regularized incomplete beta.
    if stats:
        return float(2*stats.t.sf(abs(t),df))
    if t == 0:
        return 1.
    x,a,b = df/(df+t*t), df/2,.5
    if x <= 0 or x >= 1:
        return x
    flip = x>(a+1)/(a+b+2)
    if flip:
        x,a,b=1-x,b,a
    scale=m.exp(m.lgamma(a+b)-m.lgamma(a)-m.lgamma(b)+a*m.log(x)+b*m.log1p(-x))/a
    c,d=1.,1/(1-(a+b)*x/(a+1))
    h=d
    for j in range(1,501):
        z=a+2*j
        for v in (j*(b-j)*x/((z-1)*z), -(a+j)*(a+b+j)*x/(z*(z+1))):
            d=1/(1+v*d)
            c=1+v/c
            h*=c*d
        if abs(c*d-1)<1e-14:
            return max(0.,min(1.,1-scale*h if flip else scale*h))
    raise ArithmeticError('beta convergence')

def critical(df,alpha):
    lo,hi=0.,1.
    while ttail(hi,df)>alpha:
        hi*=2
    for _ in range(60):
        mid=(lo+hi)/2
        if ttail(mid,df)>alpha:
            lo=mid
        else:
            hi=mid
    return hi

def normal(x):
    if min(x)==max(x):
        return dict(method='constant',p=None)
    if stats and 3<=len(x)<=5000:
        w,p=stats.shapiro(x)
        return dict(method='Shapiro-Wilk',statistic=float(w),p=float(p))
    if len(x)<30:
        return dict(method='小样本且无 Shapiro，无法判定',p=None)
    mu=mean(x)
    s=st.pstdev(x)
    u=[(v-mu)/s for v in x]
    jb=len(x)*(mean(v**3 for v in u)**2+(mean(v**4 for v in u)-3)**2/4)/6
    return dict(method='Jarque-Bera asymptotic',statistic=jb,p=m.exp(-jb/2))

def ranks(x):
    counts=Counter(x)
    r={}
    i=0
    for v,n in sorted(counts.items()):
        r[v]=i+(n+1)/2
        i+=n
    return [r[v] for v in x]

def corr(a,b):
    x,y=mean(a),mean(b)
    return sum((i-x)*(j-y) for i,j in zip(a,b))/m.sqrt(
        sum((i-x)**2 for i in a)*sum((j-y)**2 for j in b))

def delta(a,b):
    return 2*(sum(ranks(a+b)[:len(a)])-len(a)*(len(a)+1)/2)/(len(a)*len(b))-1

def eta(*xs):
    x=sum(xs,[])
    mu=mean(x)
    return sum(len(g)*(mean(g)-mu)**2 for g in xs)/sum((v-mu)**2 for v in x)

def bootstrap(xs,fn,alpha,paired=False):
    rng=random.Random(SEED)
    vals=[]
    for _ in range(B):
        try:
            if paired:
                pairs=rng.choices(list(zip(*xs)),k=len(xs[0]))
                v=fn(*map(list,zip(*pairs)))
            else:
                v=fn(*(rng.choices(g,k=len(g)) for g in xs))
            if m.isfinite(v):
                vals.append(v)
        except ZeroDivisionError:
            continue
    ci=[q(vals,alpha/2),q(vals,1-alpha/2)] if len(vals)>=.95*B and len(set(vals))>1 else None
    return dict(ci=ci,ci_method='percentile bootstrap',valid_resamples=len(vals))

def permute(x,fn):
    rng=random.Random(SEED)
    obs=fn(x)
    a=x.copy()
    count=0
    for _ in range(B):
        rng.shuffle(a)
        count+=fn(a)>=obs-1e-12
    return (1+count)/(1+B)

def rank_test(xs,alpha):
    x=sum(xs,[])
    n=len(x)
    r=ranks(x)
    sizes=list(map(len,xs))
    k=len(xs)
    if k==2:
        a,b=sizes
        center=a*(n+1)/2
        u=sum(r[:a])-a*(a+1)/2
        if m.comb(n,a)<=50000:
            tail=sum(abs(sum(g)-center)>=abs(sum(r[:a])-center) for g in it.combinations(r,a))
            p,how=tail/m.comb(n,a),'exact permutation'
        else:
            p,how=permute(r,lambda v:abs(sum(v[:a])-center)),'Monte Carlo'
        return dict(method='Mann-Whitney '+how,statistic=u,df=None,p=p,
                    effect='Cliff delta',estimate=delta(*xs),**bootstrap(xs,delta,alpha))
    ends=list(it.accumulate(sizes))
    def h(v):
        return sum(len(g)*(st.fmean(g)-(n+1)/2)**2
                   for g in (v[i:j] for i,j in zip([0]+ends,ends)))/variance_r
    variance_r=variance(r)
    def eps(*gs):
        z=ranks(sum(gs,[]))
        return h(z)*variance_r/variance(z)/(n-1)
    return dict(method='Kruskal-Wallis permutation',statistic=h(r),df=None,
                p=permute(r,h),effect='rank epsilon² H/(N-1)',estimate=h(r)/(n-1),
                **bootstrap(xs,eps,alpha))

def infer(xs,design,method='auto',alpha=.05):
    if not .0001<=alpha<=.2:
        raise ValueError('alpha outside supported range')
    if len(xs)<2 or min(map(len,xs))<2:
        raise ValueError('至少两组，每组至少两个有效值')
    paired=design=='paired'
    assoc=design=='association'
    if (paired or assoc) and (len(xs)!=2 or len(xs[0])!=len(xs[1])):
        raise ValueError('需要逐行对齐的两列')
    groups=[[i-j for i,j in zip(*xs)]] if paired else xs
    checks=[normal(x) for x in groups]
    if any(c['method']=='constant' for c in checks):
        raise ValueError('组内或差值零方差，暂停推断')
    hom=None
    if design=='independent':
        dev=[]
        for g in xs:
            med=median(g)
            dev.append([abs(v-med) for v in g])
        if stats and any(variance(g)>0 for g in dev):
            f,p=stats.levene(*xs,center='median')
            hom=dict(method='Brown-Forsythe',statistic=float(f),p=float(p))
        elif any(variance(g)>0 for g in dev):
            sizes=list(map(len,xs))
            ends=list(it.accumulate(sizes))
            def score(x):
                return sum(sum(x[i:j])**2/(j-i) for i,j in zip([0]+ends,ends))
            hom=dict(method='permuted absolute deviations (diagnostic)',p=permute(sum(dev,[]),score))
        else:
            hom=dict(method='绝对偏差无组内变异',p=None)
    ok=all(c['p'] is not None and c['p']>=alpha for c in checks)
    n=len(xs[0])
    k=len(xs)
    if method=='auto':
        if assoc:
            choice='spearman'
        elif paired:
            choice='paired_t' if ok and n>=10 else 'sign'
        elif k==2:
            choice='welch' if ok and min(map(len,xs))>=10 else 'rank'
        else:
            choice='anova' if ok and min(map(len,xs))>=10 and hom['p'] is not None and hom['p']>=alpha and stats else 'rank'
    else:
        choice=method
    out=dict(design=design,normality=checks,homogeneity=hom,alpha=alpha,
             n=list(map(len,xs)),selection=method,selected=choice,
             reason=('按明确计划，仍需核对诊断' if method!='auto' else
                     '关联默认单调秩相关；差值或各组 n≥10 且正态诊断未拒绝时用 t，多组另需齐性与 SciPy，否则用符号或秩检验'))
    if assoc and choice in ('spearman','pearson') and n>=4:
        a,b=xs
        if choice=='spearman':
            ar,br=map(ranks,xs)
            r=corr(ar,br)
            p=permute(br,lambda v:abs(corr(ar,v)))
            out.update(method='Spearman permutation',df=None,p=p,statistic=r,effect='rho',estimate=r,
                       **bootstrap(xs,lambda x,y:corr(ranks(x),ranks(y)),alpha,True))
        else:
            r=max(-1,min(1,corr(a,b)))
            t=r*m.sqrt((n-2)/(1-r*r)) if abs(r)<1 else None
            z=st.NormalDist().inv_cdf(1-alpha/2)/m.sqrt(n-3)
            ci=[m.tanh(m.atanh(r)+u) for u in (-z,z)] if t is not None else None
            out.update(method='Pearson t',df=n-2,p=ttail(t,n-2) if t is not None else 0.,
                       statistic=t,effect='r',estimate=r,ci=ci,ci_method='Fisher z')
    elif paired and choice=='sign':
        d=groups[0]
        pos=sum(v>0 for v in d)
        neg=sum(v<0 for v in d)
        total=pos+neg
        p=min(1,2*sum(m.comb(total,i) for i in range(min(pos,neg)+1))/2**total)
        out.update(method='exact sign',df=None,p=p,statistic=pos,zeros=n-total,
                   effect='median paired difference',estimate=median(d),**bootstrap([d],median,alpha))
    elif design=='independent' and choice=='rank':
        out.update(rank_test(xs,alpha))
    elif design=='independent' and choice=='anova' and stats:
        f,p=stats.f_oneway(*xs)
        out.update(method='one-way ANOVA',statistic=float(f),df=[k-1,sum(map(len,xs))-k],
                   p=float(p),effect='eta²',estimate=eta(*xs),**bootstrap(xs,eta,alpha))
    elif (paired and choice=='paired_t') or (design=='independent' and k==2 and choice in ('welch','student')):
        if paired:
            d=groups[0]
            diff,se,df=mean(d),stdev(d)/m.sqrt(n),n-1
            out['cohen_dz']=diff/stdev(d)
        else:
            a,b=xs
            l=len(b)
            diff=mean(a)-mean(b)
            pooled=m.sqrt(((n-1)*variance(a)+(l-1)*variance(b))/(n+l-2))
            out['cohen_d']=diff/pooled
            u,v=variance(a)/n,variance(b)/l
            se,df=m.sqrt(u+v),(u+v)**2/(u*u/(n-1)+v*v/(l-1))
            if choice=='student':
                se,df=pooled*m.sqrt(1/n+1/l),n+l-2
        width=critical(df,alpha)*se
        out.update(method=choice,statistic=diff/se,p=ttail(diff/se,df),df=df,
                   effect='mean difference',estimate=diff,ci=[diff-width,diff+width],ci_method='Student t')
    else:
        raise ValueError('设计/方法不兼容、关联 n<4 或指定 ANOVA 缺 SciPy')
    return out

def holm(tests):
    prev=0
    for i,t in enumerate(sorted(tests,key=lambda t:t['p'])):
        prev=max(prev,min(1,(len(tests)-i)*t['p']))
        t['p_holm']=prev
        t['family_size']=len(tests)
        t['reject']=prev<t['alpha']

def self_test():
    assert abs(ttail(1,1)-.5)<1e-10
    assert abs(critical(10,.05)-2.228138852)<1e-8
    assert q([1,2,3,4],.25)==1.75
    a,b=[1,2,3],[4,5,6]
    w=infer([a,b],'independent','welch')
    assert abs(w['p']-.0213116411287567)<1e-10 and w['df']==4
    r=infer([a,b],'independent')
    assert r['p']==.1 and r['estimate']==-1
    z=infer([b,[1,3,5]],'paired','paired_t')
    assert z['df']==2 and z['estimate']==2
    p=[dict(p=v,alpha=.05) for v in [.04,.01,.03]]
    holm(p)
    assert [v['p_holm'] for v in p]==[.06,.03,.06]
    assert infer([a,b,[7,8,9]],'independent')['statistic']==7.2
    assert infer([[1,2,3,4],[3,4,6,7]],'association')['estimate']==1
    print('methods OK')

if __name__=='__main__':
    import sys
    if '--self-test' in sys.argv:
        self_test()
