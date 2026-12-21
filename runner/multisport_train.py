#!/usr/bin/env python3
"""Train per-sport temperature calibration models on Live2Sport closing consensus.
This is market-probability calibration, not an independent match predictor.
No betting ROI is computed because executable, timestamped prices are unavailable.
"""
from __future__ import annotations
import csv, gzip, json, math, os
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.request import Request, urlopen

try:
    from .multisport_benchmark import (
        DATASET_URL, EXPECTED_SHA256, audit_rows, _metric, _parse_kickoff,
    )
except ImportError:
    from multisport_benchmark import (
    DATASET_URL, EXPECTED_SHA256, audit_rows, _metric, _parse_kickoff,
)
import hashlib

MIN_ROWS = 200
TEMPERATURES = [round(0.50 + i * 0.025, 3) for i in range(101)]
OUTPUT = Path(os.environ.get("QBA_MULTISPORT_MODEL_OUTPUT", "/tmp/live2sport-model.json"))
CACHE = Path(os.environ.get("QBA_MULTISPORT_CACHE", "/tmp/live2sport-2026.csv.gz"))

def ensure_data():
    if not CACHE.exists() or not CACHE.stat().st_size:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        req = Request(DATASET_URL, headers={"User-Agent":"QBA-Market-Calibration-Trainer/1.0"})
        with urlopen(req, timeout=180) as r, CACHE.open("wb") as out:
            while True:
                chunk=r.read(1024*1024)
                if not chunk: break
                out.write(chunk)
    digest=hashlib.sha256(CACHE.read_bytes()).hexdigest()
    if digest != EXPECTED_SHA256:
        raise ValueError("Pinned Live2Sport dataset SHA-256 mismatch")
    with gzip.open(CACHE,"rt",encoding="utf-8-sig",newline="") as f:
        rows=list(csv.DictReader(f))
    return rows,digest

def transform(probs, temperature):
    vals={k:max(1e-12,float(v))**(1.0/temperature) for k,v in probs.items()}
    total=sum(vals.values())
    return {k:v/total for k,v in vals.items()}

def loss(rows, temperature):
    if not rows: return None
    return sum(-math.log(max(1e-12,transform(x["probabilities"],temperature)[x["outcome"]])) for x in rows)/len(rows)

def metrics(rows, temperature):
    if not rows: return {"matches":0,"logLoss":None,"brierScore":None,"favoriteAccuracy":None}
    transformed=[]
    for x in rows:
        transformed.append({"outcome":x["outcome"],"probabilities":transform(x["probabilities"],temperature)})
    m=_metric(transformed)
    return {"matches":m["matches"],"logLoss":m["logLoss"],"brierScore":m["brierScore"],"favoriteAccuracy":m["favoriteAccuracy"]}

def run():
    raw,digest=ensure_data()
    by_sport,audit=audit_rows(raw)
    models={}
    pooled={"baseline":[],"calibrated":[]}
    for sport,items in sorted(by_sport.items()):
        items.sort(key=lambda x:x["kickoff"])
        n=len(items)
        if n < MIN_ROWS:
            models[sport]={"status":"insufficient_sample","matches":n,"minimumRequired":MIN_ROWS}
            continue
        # Strict chronological 60/20/20; same-kickoff events stay together.
        c1=items[max(1,min(n-2,int(n*.60)))]["kickoff"]
        c2=items[max(2,min(n-1,int(n*.80)))]["kickoff"]
        train=[x for x in items if x["kickoff"]<c1]
        valid=[x for x in items if c1<=x["kickoff"]<c2]
        test=[x for x in items if x["kickoff"]>=c2]
        if min(len(train),len(valid),len(test))==0:
            models[sport]={"status":"insufficient_chronological_split","matches":n}
            continue
        # Temperature is fitted on training data only. Validation/test remain untouched.
        fitted=min(TEMPERATURES,key=lambda t:(loss(train,t),abs(t-1.0)))
        base=metrics(test,1.0); calibrated=metrics(test,fitted)
        val_base=metrics(valid,1.0); val_cal=metrics(valid,fitted)
        models[sport]={
            "status":"trained","matches":n,"trainMatches":len(train),
            "validationMatches":len(valid),"testMatches":len(test),
            "trainEndUtc":c1.isoformat(),"validationEndUtc":c2.isoformat(),
            "temperature":fitted,"validationBaseline":val_base,
            "validationCalibrated":val_cal,"testBaseline":base,
            "testCalibrated":calibrated,
            "testLogLossDelta":calibrated["logLoss"]-base["logLoss"],
            "testBrierDelta":calibrated["brierScore"]-base["brierScore"],
            "interpretation":"Calibration of closing-market consensus only; not an independent forecast."
        }
        pooled["baseline"].extend(test)
        pooled["calibrated"].extend(test)
    # Aggregate metrics use each sport's own fitted temperature.
    baseline_rows=[]; calibrated_rows=[]
    for sport,items in sorted(by_sport.items()):
        m=models.get(sport,{})
        if m.get("status")!="trained": continue
        cutoff=datetime.fromisoformat(m["validationEndUtc"])
        test=[x for x in sorted(items,key=lambda x:x["kickoff"]) if x["kickoff"]>=cutoff]
        # Use only post-validation rows for final out-of-time comparison.
        baseline_rows.extend({"outcome":x["outcome"],"probabilities":x["probabilities"]} for x in test)
        calibrated_rows.extend({"outcome":x["outcome"],"probabilities":transform(x["probabilities"],m["temperature"])} for x in test)
    return {
        "status":"trained","modelType":"per_sport_temperature_scaling",
        "dataset":"Live2Sport global_sports_matches_2026","datasetRevision":"ee2dd5c",
        "license":"CC BY 4.0","attribution":"TVEvents.org / Live2Sport.com — https://tvevents.org/sports-api.php",
        "datasetSha256":digest,"checksumVerified":True,"sourceRows":audit["sourceRows"],
        "eligibleRows":audit["eligibleRows"],"trainedSports":sum(x.get("status")=="trained" for x in models.values()),
        "minimumRowsPerSport":MIN_ROWS,"split":"Chronological per-sport 60% train / 20% validation / 20% test",
        "selection":"Temperature selected on training split only by multiclass log loss; validation and test are not used for fitting.",
        "overallTestBaseline":_metric(baseline_rows),"overallTestCalibrated":_metric(calibrated_rows),
        "sports":models,"limitations":[
            "Only closing consensus probabilities are available; no pre-kickoff quote timestamps.",
            "This model recalibrates the market consensus and is not an independent predictor.",
            "No executable bookmaker prices, market limits, or complete settlement conventions; betting ROI and CLV cannot be established.",
            "One calendar year is insufficient for robust multi-season validation."
        ],"executionEnabled":False,"realMoneyExecution":False,
        "trainedAt":datetime.now(timezone.utc).isoformat()
    }

if __name__=="__main__":
    try: result=run()
    except Exception as e:
        result={"status":"unavailable","error":str(e)[:500],"executionEnabled":False,"realMoneyExecution":False}
    OUTPUT.parent.mkdir(parents=True,exist_ok=True)
    OUTPUT.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False))
