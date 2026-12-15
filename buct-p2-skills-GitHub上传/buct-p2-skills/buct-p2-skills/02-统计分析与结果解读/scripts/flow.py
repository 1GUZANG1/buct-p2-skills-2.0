"""Harbor adapter for auditable statistics."""
import argparse
import csv
import hashlib
import io
import json
import math
import os
import platform
import re
import shutil
import sqlite3
from contextlib import closing
from html import escape
from itertools import combinations
from pathlib import Path
import methods as M

def save(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    raw=json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False)
    path.write_text(raw+'\n',encoding='utf-8')

def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def fields(c):
    if isinstance(c,str):
        return [c]
    if isinstance(c,list):
        return list(dict.fromkeys(k for x in c for k in (
            [x] if isinstance(x,str) else [x.get('name') or x.get('field') or x.get('key') or x.get('id')] if isinstance(x,dict) else []) if k))
    if not isinstance(c,dict):
        return []
    keys=('required','properties','fields','output_fields','required_fields')
    if any(k in c for k in keys):
        return list(dict.fromkeys(f for k in keys for f in fields(c.get(k,[]))))
    return [k for k in c if k not in ('type','description','$schema','additionalProperties','title')]

def contract(c):
    return c.get('output_contract',c.get('output_fields',[]))

def issues(r,c):
    errors=[]
    if r.get('case_id')!=c.get('case_id') or r.get('case_id') in (None,''):
        errors.append('case_id')
    def visit(value,s,path):
        if not isinstance(s,dict):
            return
        types={'string':str,'object':dict,'array':list,'integer':int,'number':(int,float),'boolean':bool,'null':type(None)}
        t=s.get('type')
        if isinstance(t,str) and t in types and (not isinstance(value,types[t]) or
                (t in ('integer','number') and isinstance(value,bool))):
            errors.append(path+' type')
        if isinstance(s.get('enum'),list) and value not in s['enum']:
            errors.append(path+' enum')
        if isinstance(value,dict):
            props=s.get('properties',{})
            for name in s.get('required',[]) if isinstance(s.get('required'),list) else []:
                if isinstance(name,str) and name not in value:
                    errors.append(path+'.'+name)
            for name,sub in props.items():
                if name in value:
                    visit(value[name],sub,path+'.'+name)
        if isinstance(value,list):
            for i,item in enumerate(value):
                visit(item,s.get('items',{}),path+str(i))
    for k in fields(contract(c)):
        if k not in r:
            errors.append(k)
    visit(r,contract(c),'$')
    return errors

def adapt(r,c,links):
    aliases={'descriptive_statistics':'descriptive','summary_statistics':'descriptive',
             'inferential_statistics':'tests','statistical_tests':'tests','hypothesis_tests':'tests',
             'conclusions':'interpretation','findings':'interpretation','summary':'interpretation',
             'evidence':'sources','source_refs':'sources','data_quality':'quality',
             'cleaning_log':'change_records','reproducibility':'environment','outputs':'artifacts',
             'analysis_results':'main_results','results':'main_results','charts':'figures'}
    for key in fields(contract(c)):
        if key in r:
            continue
        target=links.get(key,aliases.get(key,key))
        try:
            value=r
            for part in target.split('.'):
                value=value[int(part)] if isinstance(value,list) else value[part]
            r[key]=value
            r['contract_mapping'][key]=target
        except (IndexError,KeyError,TypeError,ValueError,AttributeError):
            r[key]=None
            r['limitations'].append('契约字段待核对 '+key)
    for error in issues(r,c):
        r['limitations'].append('契约检查 '+error)
    if r['limitations'] and r['status']=='ok':
        r['status']='partial'

def decode(p):
    raw=p.read_bytes()
    for enc in (['utf-16'] if raw.startswith((b'\xff\xfe',b'\xfe\xff')) else ['utf-8-sig','gb18030']):
        try:
            t=raw.decode(enc)
            if '\0' not in t and '\ufffd' not in t:
                return t,enc
        except UnicodeError:
            continue
    raise ValueError('编码无法可靠解码')

def db(p):
    con=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True)
    con.execute('PRAGMA query_only=ON')
    return con

def quote(s):
    return '"'+s.replace('"','""')+'"'

def dataset(p,table=None,header=None):
    if table is not None:
        sql='SELECT * FROM '+quote(table)
        with closing(db(p)) as con:
            cur=con.execute(sql)
            cols=[d[0] for d in cur.description]
            rows=[list(row) for row in cur]
        meta=dict(query=sql)
    elif p.suffix.lower()=='.xlsx':
        import openpyxl
        book=openpyxl.load_workbook(p,read_only=True,data_only=True)
        if len(book.sheetnames)!=1:
            raise ValueError('多工作表需按题意先导出目标表')
        rows=list(map(list,book.active.values))
        cols=rows.pop(0)
        book.close()
        meta=dict(reader='openpyxl '+openpyxl.__version__)
    else:
        raw,enc=decode(p)
        try:
            delim=csv.Sniffer().sniff(raw[:8192],delimiters=',;\t|').delimiter
        except csv.Error:
            delim='\t' if p.suffix.lower()=='.tsv' else ','
        rows=list(csv.reader(io.StringIO(raw),delimiter=delim,strict=True))
        if not rows:
            raise ValueError('空文件')
        cols=header or rows.pop(0)
        meta=dict(encoding=enc,delimiter=delim)
    cols=[str(x) if x is not None else '' for x in cols]
    if not cols or len(set(cols))!=len(cols) or not all(x.strip() for x in cols):
        raise ValueError('空白或重复列名')
    bad=[i for i,v in enumerate(rows,1) if len(v)!=len(cols)]
    if bad:
        raise ValueError('列数异常，数据记录 '+str(bad[:10]))
    return cols,[dict(zip(cols,row)) for row in rows],meta

def probe(root):
    inv=dict(files={},tables=[],errors=[],notes={})
    case={}
    for name in ('case.json','task.md'):
        try:
            t,enc=decode(root/name)
            if name=='case.json':
                case=json.loads(t)
                if not isinstance(case,dict):
                    case={}
                    raise ValueError('case.json 必须为对象')
            else:
                inv['task']=t
        except Exception as e:
            inv['errors'].append(name+' '+str(e))
    inv.update(case=case,keys=fields(contract(case)))
    for p in sorted(root.rglob('*')):
        if not p.is_file() or p.is_symlink() or root.resolve() not in p.resolve().parents:
            continue
        name=p.relative_to(root).as_posix()
        ext=p.suffix.lower()
        try:
            inv['files'][name]=digest(p)
            if name in ('case.json','task.md'):
                continue
            if ext in ('.sqlite','.db','.sqlite3','.db3'):
                with closing(db(p)) as con:
                    for (table,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
                        if table.startswith('sqlite_'):
                            continue
                        info=con.execute('PRAGMA table_info('+quote(table)+')').fetchall()
                        inv['tables'].append(dict(source=name,table=table,schema=info,
                            columns=[v[1] for v in info],n=con.execute('SELECT count(*) FROM '+quote(table)).fetchone()[0]))
            elif ext in ('.csv','.tsv','.data','.xlsx'):
                cols,data,meta=dataset(p,header=case.get('analysis',{}).get('header') if isinstance(case.get('analysis'),dict) else None)
                inv['tables'].append(dict(source=name,columns=cols,n=len(data),sample=data[:2],**meta))
            elif ext in ('.md','.json','.txt','.sql','.names','.yaml','.yml'):
                inv['notes'][name]=decode(p)[0][:8000]
        except Exception as e:
            inv['errors'].append(name+' '+str(e))
    return inv

def makeplan(c,inv,explicit):
    p={k:c[k] for k in ('group','outcome','outcomes','design','id_column','units','table','alpha','method','data_file') if k in c}
    for key in ('analysis_plan','analysis'):
        if isinstance(c.get(key),dict):
            p.update(c[key])
    p.update(explicit)
    src=p.get('source',p.get('data_file'))
    matches=[v for v in inv['tables'] if (not src or v['source']==str(src).removeprefix('/input/')) and
             (not p.get('table') or v.get('table')==p['table'])]
    if len(matches)!=1:
        raise ValueError('需指定唯一 source/table，候选数 '+str(len(matches)))
    p.update(source=matches[0]['source'],table=matches[0].get('table'))
    if 'outcome' in p and 'outcomes' not in p:
        p['outcomes']=[p['outcome']]
    p.setdefault('design','descriptive')
    p.setdefault('alpha',.05)
    p.setdefault('method','auto')
    p.setdefault('missing',['','na','n/a','null','nan','?'])
    p.setdefault('deduplicate',False)
    return p

def prepare(rows,cols,p,r):
    nulls={str(x).strip().casefold() for x in p['missing']}|{''}
    def absent(x):
        return x is None or str(x).strip().casefold() in nulls
    key=p.get('id_column')
    group=p.get('group')
    design=p['design']
    if design not in ('descriptive','independent','paired','association'):
        raise ValueError('未知设计 '+str(design))
    if design=='independent' and not group:
        raise ValueError('缺少分组字段')
    if design in ('paired','association') and group:
        raise ValueError('配对或关联需宽表，两列同一观测')
    selected=p.get('outcomes',[])
    if isinstance(selected,str):
        selected=[selected]
    if len(set(selected))!=len(selected):
        raise ValueError('重复指标')
    missing=[c for c in selected+[group,key] if c and c not in cols]
    if missing:
        raise ValueError('缺列 '+str(missing))
    if not rows:
        raise ValueError('空表')
    qc=r['quality']
    qc.update(n_raw=len(rows),columns={},duplicates={},conflicts={},missing_id=[],missing_group=[])
    seen={}
    ids={}
    kept={}
    for i,row in enumerate(rows,1):
        sig=tuple(row.values())
        if sig in seen:
            qc['duplicates'][i]=seen[sig]
            if p['deduplicate'] is True:
                r['change_records'].append(dict(record=i,action='remove exact duplicate',original=seen[sig]))
                continue
        seen.setdefault(sig,i)
        if key:
            if absent(row[key]):
                qc['missing_id'].append(i)
            else:
                ids.setdefault(row[key],[]).append(i)
        kept[i]=row
    qc.update(n_retained=len(kept),conflicts={k:v for k,v in ids.items() if len(v)>1})
    if qc['duplicates'] and not p['deduplicate']:
        r['uncertainty'].append('整行相同记录保留，核实独立性')
    if qc['conflicts'] or qc['missing_id']:
        r['limitations'].append('主键冲突或缺失，保留描述并暂停推断')
    values={}
    for c in cols:
        valid={}
        miss=[]
        invalid=[]
        for i,row in kept.items():
            x=row[c]
            if absent(x):
                miss.append(i)
                continue
            try:
                v=float(x)
                if not math.isfinite(v):
                    raise ValueError
                valid[i]=v
            except (ValueError,TypeError):
                invalid.append(i)
        qc['columns'][c]=dict(missing=miss,missing_rate=len(miss)/len(kept),numeric_n=len(valid),
                               non_numeric=invalid,distinct=len({row[c] for row in kept.values() if not absent(row[c])}))
        if c in selected or (not selected and c not in (key,group) and valid and not invalid and
                              not re.search(r'(^id$|_id$|编号|日期|^date$)',c,re.I)):
            values[c]=valid
            if invalid:
                r['limitations'].append(c+' 非数值或非有限值见 quality')
            if len(miss)>=.3*len(kept):
                r['limitations'].append(c+' 缺失≥30%，核查选择偏差')
    if not selected:
        r['limitations'].append('自动筛选数值列仅作探索，需核实指标、分组及设计')
        design='descriptive'
    if not values:
        raise ValueError('无可用数值列')
    groups={}
    for i,row in kept.items():
        if group and absent(row[group]):
            qc['missing_group'].append(i)
            continue
        label=str(row[group]) if group else 'all'
        groups.setdefault(label,[]).append(i)
    if qc['missing_group']:
        r['uncertainty'].append('分组缺失记录未入组')
    if not groups:
        raise ValueError('分组全缺失')
    labels=list(map(str,p.get('order',list(groups))))
    if len(labels)!=len(groups) or set(labels)!=set(groups):
        raise ValueError('order 必须覆盖全部有效组且无重复')
    if len(groups)>50:
        raise ValueError('分组超过50，需核实字段或指定分层方案')
    r['clean']=[dict(record=i,group=str(row[group]) if group and not absent(row[group]) else None,
                     values={c:v.get(i) for c,v in values.items()}) for i,row in kept.items()]
    r['change_records'].append(dict(action='逐指标排除缺失/解析失败，异常保留',records='quality.columns / descriptive'))
    if qc['conflicts'] or qc['missing_id']:
        design='descriptive'
    if design in ('paired','association'):
        if len(values)!=2:
            raise ValueError('要求两列')
        complete=sorted(set.intersection(*(set(x) for x in values.values())))
        qc['incomplete_pairs']=sorted(set(kept)-set(complete))
        groups={'all':complete}
    return values,groups,labels,design

def chart(path,series,title,design):
    pts=sum(series.values(),[])
    if not pts:
        return
    def scale(x,lo,hi):
        return (x-lo)/(hi-lo or 1)
    scatter=design=='association'
    w=800
    h=440 if scatter else 95+68*len(series)
    svg=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}">',
         '<rect width="100%" height="100%" fill="white"/>',
         '<g font-family="sans-serif" font-size="13" fill="#162c40">',
         f'<text x="16" y="24">{escape(title)}</text>']
    if scatter:
        a,b=series.values()
        svg.append(f'<text x="16" y="48">x [{min(a):.5g}, {max(a):.5g}]    y [{min(b):.5g}, {max(b):.5g}]</text>')
        svg.append('<path d="M60 70 V400 H760" stroke="#354759" fill="none"/>')
        for u,v in zip(a,b):
            x=60+700*scale(u,min(a),max(a))
            y=400-330*scale(v,min(b),max(b))
            svg.append(f'<circle cx="{x}" cy="{y}" r="3" fill="#087c77" opacity=".55"><title>{u}, {v}</title></circle>')
    else:
        lo,hi=min(pts),max(pts)
        def x(v):
            return 40+710*scale(v,lo,hi)
        if design=='paired':
            for a,b in zip(*series.values()):
                svg.append(f'<path d="M{x(a)} 79 L{x(b)} 147" stroke="#9cabb4" opacity=".35"/>')
        for j,(label,arr) in enumerate(series.items()):
            y=79+68*j
            svg.append(f'<text x="16" y="{y-23}">{escape(label)} (n={len(arr)})</text>')
            if arr:
                a,b,c=[x(M.q(arr,p)) for p in (.25,.5,.75)]
                svg.append(f'<rect x="{a}" y="{y-12}" width="{c-a}" height="24" fill="#d7efec"/>')
                for i,v in enumerate(arr):
                    dy=0 if design=='paired' else (i*7)%21-10
                    svg.append(f'<circle cx="{x(v)}" cy="{y+dy}" r="3" fill="#087c77" opacity=".55"><title>{v}</title></circle>')
                svg.append(f'<path d="M{b} {y-15} v30" stroke="#ba4517" stroke-width="3"/>')
        for j in range(6):
            svg.append(f'<text x="{40+142*j}" y="{h-15}" text-anchor="middle">{lo+(hi-lo)*j/5:.5g}</text>')
    path.write_text(''.join(svg)+'</g></svg>',encoding='utf-8')

def analyze(rows,cols,p,r,out):
    values,groups,labels,design=prepare(rows,cols,p,r)
    units=p.get('units',{})
    series={}
    jobs=[]
    def job(name,labels,xs,method):
        try:
            t=M.infer(xs,design,method,p['alpha'])
            t.update(outcome=name,order=labels)
            r['tests'].append(t)
            if t['ci'] is None:
                r['limitations'].append(str(name)+' 区间退化或重采样有效数不足')
            if min(t['n'])<10:
                r['uncertainty'].append(str(name)+' 样本小，离散 p 值或重采样区间可能不稳定')
        except Exception as e:
            r['limitations'].append(str(name)+' '+str(labels)+' '+str(e))
    def plot(data,title):
        name='figure'+str(len(r['figures'])+1)+'.svg'
        if any(data.values()):
            chart(out/name,data,title,design)
            r['figures'].append(name)
    for c,v in values.items():
        unit=units.get(c) or '未知'
        if unit=='未知':
            r['limitations'].append(c+' 单位待核实')
        desc=r['descriptive'][c]={}
        data={}
        for label in labels:
            ids=groups[label]
            valid=[i for i in ids if i in v]
            arr=data[label]=[v[i] for i in valid]
            d=desc[label]=M.summary(arr)
            d.update(unit=unit,records=valid,excluded=[i for i in ids if i not in v],n_base=len(ids))
            if not arr:
                r['limitations'].append(c+' '+label+' 无有效值')
                continue
            low,high=d['fences']
            d['outliers']=[i for i in valid if not low<=v[i]<=high]
            if d['outliers']:
                keep=[v[i] for i in valid if i not in d['outliers']]
                d['sensitivity_mean_without_flags']=M.mean(keep) if keep else None
                r['uncertainty'].append(c+' '+label+' 有 IQR 标记，主结果保留，参照敏感性均值')
        if design in ('paired','association'):
            series[c]=data['all']
        else:
            plot(data,c+' ('+unit+')')
            if design=='independent':
                jobs.append((c,labels,list(data.values()),p['method']))
                if p.get('posthoc') and len(labels)>2:
                    for a,b in combinations(labels,2):
                        jobs.append((c,[a,b],[data[a],data[b]],p.get('pair_method','auto')))
    if series:
        names=list(series)
        plot(series,' / '.join(c+' ('+units.get(c,'?')+')' for c in names))
        if design=='paired' and (not units.get(names[0]) or units.get(names[0])!=units.get(names[1])):
            r['limitations'].append('配对单位不一致或未知，暂停推断')
        else:
            jobs.append((names,names,list(series.values()),p['method']))
    for args in jobs:
        job(*args)
    M.holm(r['tests'])
    for t in r['tests']:
        test=t['method']
        unit=units.get(t['order'][0] if design=='paired' else str(t['outcome']),'未知') if 'difference' in t['effect'] else '无量纲'
        t['effect_unit']=unit
        ci=t['ci']
        interval=f"[{ci[0]:.5g}, {ci[1]:.5g}]" if ci else '不可估'
        decision='达到校正显著性阈值' if t['reject'] else '证据不足以拒绝原假设，不能推断等效'
        direction=('总体组间差异，不能定位组对' if len(t['order'])>2 else
                   '相关方向' if design=='association' else '第一组相对第二组')
        r['interpretation'].append(f"{t['outcome']} {t['order']} {direction}，{test}，n={t['n']}，"
            f"{t['effect']}={t['estimate']:.5g} {unit}，{100*(1-t['alpha']):g}% 单项 CI {interval}，"
            f"p={t['p']:.5g}，Holm p={t['p_holm']:.5g}，{decision}。")
    if not r['tests']:
        for c,desc in r['descriptive'].items():
            for label,d in desc.items():
                if d['n']:
                    r['interpretation'].append(f"{c} {label} n={d['n']}，均值 {d['mean']:.5g}，中位数 {d['median']:.5g} {d['unit']}，仅描述。")
    r['interpretation'].append('需结合领域最小重要差异判断实际意义。相关或组间差异不能单独支持因果。')
    r['uncertainty'].append('独立性依赖设计。区间针对参数，未作同时覆盖校正。秩检验比较分布，区间与检验可能对应不同原假设。')
    if len(jobs)!=len(r['tests']):
        r['limitations'].append('Holm 仅覆盖成功计算的比较，计划不完整，勿作确证结论')

def execute(root,work,out,explicit):
    inv=probe(root)
    save(work/'inventory.json',inv)
    c=inv['case']
    out.mkdir(parents=True,exist_ok=True)
    r=dict(case_id=c.get('case_id'),status='partial',sources=inv['files'],limitations=inv['errors'].copy(),
           uncertainty=[],change_records=[],quality={},tests=[],descriptive={},interpretation=[],figures=[],
           environment=dict(python3=platform.python_version(),sqlite=sqlite3.sqlite_version,
               scipy=M.scipy.__version__ if M.stats else None,seed=M.SEED,resamples=M.B),
           contract_mapping={},artifacts=['inventory.json','flow.py','methods.py','result.json'])
    for file in ('flow.py','methods.py'):
        src=Path(__file__).with_name(file)
        if src.resolve()!=(out/file).resolve():
            shutil.copyfile(src,out/file)
        r['environment'][file]=digest(src)
    save(out/'inventory.json',inv)
    save(out/'result.json',r)
    p={}
    try:
        p=makeplan(c,inv,explicit)
        r['rules']=p
        save(out/'plan.json',p)
        r['artifacts'].append('plan.json')
        src=root/p['source']
        snap=out/('snapshot'+src.suffix)
        shutil.copyfile(src,snap)
        if digest(snap)!=inv['files'][p['source']]:
            raise ValueError('快照哈希变化')
        r['artifacts'].append(snap.name)
        cols,rows,meta=dataset(snap,p['table'],p.get('header'))
        r['source_details']=meta
        save(out/'raw.json',rows)
        r['artifacts'].append('raw.json')
        analyze(rows,cols,p,r,out)
        r['status']='ok'
    except Exception as e:
        r['status']='partial' if r['descriptive'] else 'blocked'
        r['limitations'].append(type(e).__name__+' '+str(e))
    if 'clean' in r:
        save(out/'clean.json',r.pop('clean'))
        r['cleaned_data']='clean.json'
        r['artifacts'].append('clean.json')
    r['artifacts'].extend(r['figures'])
    r['main_results']=dict(descriptive=r['descriptive'],tests=r['tests'])
    r['effect_sizes']=[{k:t[k] for k in ('outcome','order','effect','estimate','effect_unit')} for t in r['tests']]
    r['confidence_intervals']=[{k:t[k] for k in ('outcome','order','ci','ci_method','alpha')} for t in r['tests']]
    r['assumptions']=[{k:t[k] for k in ('outcome','order','normality','homogeneity')} for t in r['tests']]
    r['artifacts'].append('report.md')
    adapt(r,c,p.get('mapping',{}))
    report=['# '+str(r['case_id'])+' / '+r['status'], '## 结果']+r['interpretation']
    for t in r['tests']:
        report.append(f"{t['outcome']} {t['order']} 统计量 {t['statistic']}，df {t['df']}。{t['reason']}")
    report+=['## 图表']+[f'![{f}]({f})' for f in r['figures']]
    report+=['## 限制与复核']+r['limitations']+r['uncertainty']+['原始记录见 raw.json，记录从 1 起。计算口径、诊断、字段级审计及运行版本见 result.json。']
    (out/'report.md').write_text('\n\n'.join(report),encoding='utf-8')
    save(out/'result.json',r)
    print(r['status'],r['limitations'])

def check(root,out):
    c=read(root/'case.json')
    r=read(out/'result.json')
    errors=issues(r,c)
    for k in ('status','sources','limitations','uncertainty','change_records','artifacts'):
        if k not in r:
            errors.append(k)
    for f in r['artifacts']:
        if not (out/f).is_file() or not (out/f).stat().st_size:
            errors.append(f)
    for f,h in r['sources'].items():
        if not (root/f).is_file() or digest(root/f)!=h:
            errors.append('source '+f)
    for f in r['artifacts']:
        if f.startswith('snapshot.') and digest(out/f)!=r['sources'][r['rules']['source']]:
            errors.append('snapshot')
    if 'cleaned_data' in r:
        records={v['record']:v['values'] for v in read(out/r['cleaned_data'])}
        for col,groups in r['descriptive'].items():
            for group,d in groups.items():
                values=[records[i][col] for i in d['records']]
                if any(d.get(k)!=v for k,v in M.summary(values).items()):
                    errors.append('recompute '+col+' '+group)
    verified=[]
    for t in r['tests']:
        def sample(col,label):
            return [records[i][col] for i in r['descriptive'][col][label]['records']]
        if t['design']=='independent':
            samples=[sample(t['outcome'],g) for g in t['order']]
        else:
            samples=[sample(col,'all') for col in t['order']]
        verified.append(M.infer(samples,t['design'],t['selection'],t['alpha']))
    M.holm(verified)
    for t,v in zip(r['tests'],verified):
        if any(t.get(k)!=x for k,x in v.items()):
            errors.append('recompute '+str(t['outcome']))
    for name,path in r['contract_mapping'].items():
        v=r
        for k in path.split('.'):
            v=v[int(k)] if isinstance(v,list) else v[k]
        if r[name]!=v:
            errors.append(name+' mapping')
    for t in r['tests']:
        if not 0<=t['p']<=t['p_holm']<=1 or (t['ci'] and t['ci'][0]>t['ci'][1]):
            errors.append('inference')
    if r['status']=='ok' and (r['limitations'] or not r['descriptive']):
        errors.append('unsupported ok')
    if r['status']!='ok' and not r['limitations']:
        errors.append('缺失败依据')
    print('contract',fields(contract(c)),r['status'],'errors',errors,'limitations',r['limitations'])
    if errors:
        raise SystemExit(1)

def self_test():
    for schema in [{'required':['score']},{'properties':{'score':{'type':'number'}}},
                   {'fields':[{'name':'score'}]},['score'],{'output_fields':['score']}]:
        c=dict(case_id='x',output_contract=schema)
        r=dict(case_id='x',status='ok',limitations=[],tests=[dict(p=.25)],contract_mapping={})
        adapt(r,c,{'score':'tests.0.p'})
        assert r['score']==.25 and not issues(r,c)
        del r['score']
        assert issues(r,c)
    print('5 contracts OK')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['probe','run','check'],nargs='?')
    parser.add_argument('--self-test',action='store_true')
    parser.add_argument('--input',type=Path,default=os.getenv('STAT_INPUT','/input'))
    parser.add_argument('--work',type=Path,default=os.getenv('STAT_WORK','/app/work'))
    parser.add_argument('--output',type=Path,default=os.getenv('STAT_OUTPUT','/app/output'))
    parser.add_argument('--plan',type=Path)
    a=parser.parse_args()
    if a.self_test:
        self_test()
    elif a.action=='probe':
        v=probe(a.input)
        save(a.work/'inventory.json',v)
        print(json.dumps(v,ensure_ascii=False)[:8000])
    elif a.action=='run':
        execute(a.input,a.work,a.output,read(a.plan) if a.plan else {})
    elif a.action=='check':
        check(a.input,a.output)
    else:
        parser.error('choose action')
