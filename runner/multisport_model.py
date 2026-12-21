#!/usr/bin/env python3
"""Leakage-safe per-sport temperature calibration for Live2Sport market probabilities.
This calibrates published consensus probabilities; it is NOT an independent predictor.
"""
from __future__ import annotations
import json, math, os
from datetime import datetime, timezone
from pathlib import Path
try:
    from . import multisport_benchmark as bench
except ImportError:
    import multisport_benchmark as bench

def nll(rows, temperature):
    total=0.0
    for row in rows:
        p=row["probabilities"]; keys=tuple(p)
        logits=[math.log(max(1e-12,p[k]))/temperature for k in keys]
        peak=max(logits); ex=[math.exp(v-peak) for v in logits]; z=sum(ex)
        calibrated={k:v/z for k,v in zip(keys,ex)}
        total-=math.log(max(1e-12,calibrated[row["outcome"]]))
    return total/len(rows) if rows else None

def fit_temperature(rows):
    if len(rows)<30: return 1.0
    lo,hi=0.25,4.0
    # deterministic golden-section minimization on TRAIN only
    gr=(math.sqrt(5)-1)/2
    c=hi-gr*(hi-lo); d=lo+gr*(hi-lo)
    for _ in range(100):
        if nll(rows,c)<=nll(rows,d):
            hi,d=d,c; c=hi-gr*(hi-lo)
        else:
            lo,c=c,d; d=lo+gr*(hi-lo)
    return (lo+hi)/2

def score(rows,temp):
    if not rows:return {"matches":0,"logLoss":None,"brierScore":None,"favoriteAccuracy":None}
    ll=br=acc=0.0
    for r in rows:
        p=r["probabilities"]; keys=tuple(p)
        logits=[math.log(max(1e-12,p[k]))/temp for k in keys]
        peak=max(logits); ex=[math.exp(v-peak) for v in logits]; z=sum(ex)
        q={k:v/z for k,v in zip(keys,ex)}
        ll-=math.log(max(1e-12,q[r["outcome"]]))
        br+=sum((q[k]-(1.0 if k==r["outcome"] else 0.0))**2 for k in keys)
        acc+=int(max(keys,key=lambda k:q[k])==r["outcome"])
    n=len(rows)
    return {"matches":n,"logLoss":ll/n,"brierScore":br/n,"favoriteAccuracy":acc/n}

def train(cache_path=None):
    report=bench.run(cache_path)
    path=Path(cache_path or os.environ.get("QBA_MULTISPORT_CACHE","/tmp/qba-multisport-2026.csv.gz"))
    import gzip,csv
    with gzip.open(path,"rt",encoding="utf-8-sig",newline="") as f: rows=list(csv.DictReader(f))
    grouped,audit=bench.audit_rows(rows)
    models={}
    total_train=total_test=0
    for sport,items in sorted(grouped.items()):
        items.sort(key=lambda x:x["kickoff"])
        if len(items)<50:
            models[sport]={"status":"insufficient_sample","matches":len(items)}
            continue
        cut=items[int(len(items)*.70)]["kickoff"]
        train_rows=[x for x in items if x["kickoff"]<cut]
        test_rows=[x for x in items if x["kickoff"]>=cut]
        if len(train_rows)<30 or len(test_rows)<10:
            models[sport]={"status":"insufficient_sample","matches":len(items)}
            continue
        temp=fit_temperature(train_rows)
        before=score(test_rows,1.0); after=score(test_rows,temp)
        models[sport]={"status":"trained","matches":len(items),"trainMatches":len(train_rows),
          "testMatches":len(test_rows),"temperature":temp,"testBefore":before,"testAfter":after,
          "improvedLogLoss":after["logLoss"]<before["logLoss"],
          "improvedBrier":after["brierScore"]<before["brierScore"],
          "modelType":"market_probability_temperature_calibration"}
        total_train+=len(train_rows); total_test+=len(test_rows)
    return {"status":"trained","modelVersion":"live2sport-temp-cal-v1","trainedAt":datetime.now(timezone.utc).isoformat(),
      "datasetRevision":report["datasetRevision"],"fileSha256":report["fileSha256"],
      "checksumVerified":report["sourceChecksumVerified"],"sourceRows":audit["sourceRows"],
      "eligibleRows":audit["eligibleRows"],"sourceSports":audit["sourceSports"],
      "eligibleSports":audit["eligibleSports"],"trainMatches":total_train,"testMatches":total_test,
      "models":models,"method":"Per-sport chronological 70/30; temperature fitted only on earlier 70%; final metrics on later 30%.",
      "interpretation":"Calibration of published closing consensus only. Not an independent match predictor; no ROI/CLV claim.",
      "executionEnabled":False,"realMoneyExecution":False}

if __name__=="__main__":
    print(json.dumps(train(),ensure_ascii=False))
