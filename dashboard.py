import subprocess

import pandas as pd
import requests
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from sklearn.ensemble import RandomForestClassifier

PROM = "http://localhost:9090/api/v1/query"
WORKERS = ["wattwise-cpu-worker", "wattwise-memory-worker"]
F = ["container_cpu_percent", "container_memory_mb"]

data = pd.read_csv("data/raw/telemetry.csv").dropna(subset=F)
model = RandomForestClassifier(random_state=42).fit(data[F], data["workload_type"])
app = FastAPI()


def q(query):
    result = requests.get(PROM, params={"query": query}, timeout=5).json()["data"]["result"]
    return round(float(result[0]["value"][1]), 2) if result else None


@app.get("/live")
def live():
    cpu = q('100*(1-avg(rate(node_cpu_seconds_total{mode="idle"}[30s])))')
    mem = q("100*(1-node_memory_MemAvailable_bytes/node_memory_MemTotal_bytes)")
    workers = []
    for name in WORKERS:
        cid = subprocess.run(["docker", "inspect", "-f", "{{.Id}}", name],
                             capture_output=True, text=True).stdout.strip()
        c_cpu = c_mem = pred = conf = decision = None
        if cid:
            c_cpu = q(f'100*rate(container_cpu_usage_seconds_total{{id="/docker/{cid}",cpu="total"}}[30s])')
            c_mem = q(f'container_memory_working_set_bytes{{id="/docker/{cid}"}}/1048576')
        if None not in (cpu, mem, c_cpu, c_mem):
            row = pd.DataFrame([[c_cpu, c_mem]], columns=F)
            pred = str(model.predict(row)[0])
            conf = round(float(model.predict_proba(row)[0].max()) * 100)
            need_cpu, need_mem = (15, 5) if pred == "cpu_intensive" else (5, 15)
            fits = cpu + need_cpu <= 90 and mem + need_mem <= 90
            decision = "Place on node-01" if fits else "No feasible node"
        workers.append({"name": name, "cpu": c_cpu, "memory": c_mem,
                        "pred": pred, "conf": conf, "decision": decision})
    return {"cpu": cpu, "memory": mem, "workers": workers}


PAGE = """<!doctype html><meta charset="utf-8"><title>WATTWISE</title>
<style>
body{font-family:system-ui,sans-serif;background:#0b1120;color:#e2e8f0;max-width:1100px;margin:24px auto;padding:0 16px}
.grid{display:grid;grid-template-columns:1fr 1fr;gap:16px}
.card{background:#1e293b;border:1px solid #334155;border-radius:14px;padding:20px;margin-bottom:16px}
.big{font-size:44px;font-weight:700}.blue{color:#38bdf8}.pink{color:#f472b6}
small,th{color:#94a3b8}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:10px;border-bottom:1px solid #334155}
svg{width:100%;height:200px}
</style>
<h1> WATTWISE Live Dashboard</h1><p><small id="st">Loading...</small></p>
<div class="grid">
<div class="card"><small>Node CPU</small><div class="big blue"><span id="cpu">-</span>%</div></div>
<div class="card"><small>Node Memory</small><div class="big pink"><span id="mem">-</span>%</div></div>
</div>
<div class="card"><small>Usage history (0 to 100%)</small>
<svg viewBox="0 0 590 100" preserveAspectRatio="none">
<path d="M0 25H590M0 50H590M0 75H590" stroke="#334155" fill="none"/>
<polyline id="l1" fill="none" stroke="#38bdf8" stroke-width="2"/>
<polyline id="l2" fill="none" stroke="#f472b6" stroke-width="2"/></svg></div>
<div class="card"><table><thead><tr><th>Container<th>CPU %<th>Memory MB<th>ML prediction
<th>Confidence %<th>Decision</tr></thead><tbody id="rows"></tbody></table></div>
<script>
const hist=[];
const line=k=>hist.map((h,i)=>i*10+","+(100-h[k])).join(" ");
async function tick(){
 try{
  const r=await fetch("/live"); if(!r.ok) throw 0;
  const d=await r.json();
  cpu.textContent=d.cpu??"-"; mem.textContent=d.memory??"-";
  if(d.cpu!=null&&d.memory!=null) hist.push(d);
  if(hist.length>60) hist.shift();
  l1.setAttribute("points",line("cpu")); l2.setAttribute("points",line("memory"));
  rows.innerHTML=d.workers.map(w=>"<tr>"+[w.name,w.cpu,w.memory,w.pred,w.conf,w.decision]
   .map(v=>"<td>"+(v??"-")).join("")).join("");
  st.textContent="Live · updated "+new Date().toLocaleTimeString();
 }catch(e){st.textContent="Data unavailable. Check Docker and Prometheus."}
 setTimeout(tick,3000);
}
tick();
</script>"""


@app.get("/", response_class=HTMLResponse)
def home():
    return PAGE