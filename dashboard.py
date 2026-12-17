import subprocess

import joblib
import pandas as pd
import requests
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

PROM = "http://localhost:9090/api/v1/query"
WORKERS = ["wattwise-cpu-worker", "wattwise-memory-worker"]
saved = joblib.load("ml/wattwise_model.pkl")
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
        c_cpu = c_mem = prediction = confidence = decision = None
        if cid:
            c_cpu = q(f'100*rate(container_cpu_usage_seconds_total{{id="/docker/{cid}",cpu="total"}}[30s])')
            c_mem = q(f'container_memory_working_set_bytes{{id="/docker/{cid}"}}/1048576')

        features = {"node_cpu_percent": cpu, "node_memory_percent": mem,
                    "container_cpu_percent": c_cpu, "container_memory_mb": c_mem}
        if None not in features.values():
            row = pd.DataFrame([features])[saved["features"]]
            prediction = str(saved["model"].predict(row)[0])
            confidence = round(float(saved["model"].predict_proba(row)[0].max()), 2)
            # Placement rule: assumed need per type, node must stay under 90%.
            need_cpu, need_mem = (15, 5) if prediction == "cpu_intensive" else (5, 15)
            fits = cpu + need_cpu <= 90 and mem + need_mem <= 90
            decision = "PLACE on node-01" if fits else "NO FEASIBLE NODE"

        workers.append({"name": name, "cpu": c_cpu, "memory": c_mem,
                        "prediction": prediction, "confidence": confidence,
                        "decision": decision})

    return {"cpu": cpu, "memory": mem, "workers": workers}


PAGE = """<!doctype html><meta charset="utf-8"><title>WATTWISE</title>
<style>
body{font-family:sans-serif;background:#0f172a;color:#e2e8f0;margin:24px}
.card{background:#1e293b;border-radius:10px;padding:16px;margin-bottom:16px}
.big{font-size:32px;margin-right:32px}
table{width:100%;border-collapse:collapse}td,th{text-align:left;padding:8px}
svg{width:100%;height:180px}
</style>
<h1>WATTWISE Live Dashboard</h1><p id="st">Loading...</p>
<div class="card"><span class="big" style="color:#38bdf8">CPU <b id="cpu">-</b>%</span>
<span class="big" style="color:#f472b6">Memory <b id="mem">-</b>%</span>
<svg viewBox="0 0 590 100" preserveAspectRatio="none">
<polyline id="l1" fill="none" stroke="#38bdf8" stroke-width="2"/>
<polyline id="l2" fill="none" stroke="#f472b6" stroke-width="2"/></svg></div>
<div class="card"><table><thead><tr><th>Container<th>CPU %<th>Memory MB<th>ML prediction
<th>Confidence<th>Decision</tr></thead><tbody id="rows"></tbody></table></div>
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
  rows.innerHTML=d.workers.map(w=>"<tr>"+[w.name,w.cpu,w.memory,w.prediction,w.confidence,w.decision]
   .map(v=>"<td>"+(v??"-")).join("")).join("");
  st.textContent="Updated "+new Date().toLocaleTimeString();
 }catch(e){st.textContent="Data unavailable. Check Docker and Prometheus."}
 setTimeout(tick,3000);
}
tick();
</script>"""


@app.get("/", response_class=HTMLResponse)
def home():
    return PAGE