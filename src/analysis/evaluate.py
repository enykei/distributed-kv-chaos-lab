"""Post-fit scoring. Only this stage opens the sealed manifest."""
import json
import numpy as np
import pandas as pd
from src.analysis.report import path, plt, save
from src.chaos_proxy.proxy import Schedule


def score(label, frame, truth, models, axes):
    t = frame.timestamp.to_numpy()
    states = [truth.at(float(i)) for i in t]
    params = dict(arrival={},delay={},loss={},partition={})
    if truth.partition:
        _,start,end = truth.partition
        params["partition"].update(start=start,end=end)
    if truth.ramp:
        m,start = truth.ramp
        params["loss"].update(m=m,start=start)
    if truth.exponential:
        d,k,start = truth.exponential
        params["delay"].update(d=d,k=k,start=start)
    if truth.jump:
        height,start = truth.jump
        params["delay"].update(height=height,start=start)
    if truth.pulse:
        height,period,width = truth.pulse
        params["delay"].update(height=height,period=period,width=width)
    rows = []
    for ax,(channel,expected) in zip(axes,params.items()):
        model = models[channel]
        beta = model["parameters"]
        fitted = np.array(model["curve"])
        if channel=="partition":
            hidden = np.array([float(s["blocked"] is not None) for s in states])
            observed = frame.timeout_rate
            scale = max(.01,beta.get("height",.6))
            observed = observed/scale
            fitted = fitted/scale
        else:
            hidden = np.array([s[channel] for s in states])
            if channel=="arrival":
                observed = frame.arrival_rate
                expected["base"] = truth.base
            elif channel=="loss":
                observed = 1-np.cbrt(np.clip(1-frame.error_rate+frame.timeout_rate,0,1))
            else:
                observed = frame.p50_ms-beta["base"]
                fitted -= beta["base"]
        residual = fitted-hidden
        row = dict(scenario=label,channel=channel,model=model["model"],bic=model["bic"],
                   rmse=np.sqrt(np.mean(residual**2)),
                   r2=1-np.mean(residual**2)/hidden.var() if hidden.var()>1e-12 else np.nan)
        for name,value in expected.items():
            row["delta_"+name] = abs(beta.get(name,np.nan)-value)
        if channel=="arrival":
            waves = list(beta.get("waves",[]))
            for i,(amp,freq,phase) in enumerate(truth.waves):
                if waves:
                    match = min(waves,key=lambda p:abs(p["f"]-freq))
                    waves.remove(match)
                    suffix = str(i+1) if i else ""
                    row["delta_f"+suffix] = abs(freq-match["f"])
                    row["delta_A"+suffix] = abs(amp-match["A"])
                    row["delta_phi"+suffix] = abs(np.angle(np.exp(1j*(phase-match["phi"]))))
        rows.append(row)
        ax.scatter(t,observed,s=6,alpha=.45,label="Observed")
        ax.plot(t,hidden,color="#182f46",lw=1.8,label="Hidden")
        ax.plot(t,fitted,"--",color="#e76f51",lw=1.6,label="Estimated")
        ax.set_title(f"{label[-2:]} · {channel} / {model['model']}",fontsize=10)
    return rows


def main():
    estimates = json.loads(path("results/estimates.json").read_text())
    manifest = json.loads(path("ground_truth_secret/scenarios_manifest.json").read_text())
    if estimates.keys()!=manifest.keys():
        raise ValueError("scenario mismatch")
    fig,axes = plt.subplots(len(manifest),4,figsize=(16,22),squeeze=False)
    rows = []
    for row,(label,description) in zip(axes,manifest.items()):
        frame = pd.read_csv(path("telemetry/"+label+".csv"))
        rows.extend(score(label,frame,Schedule(**description["coefficients"]),estimates[label],row))
    fig.legend(*axes[0,0].get_legend_handles_labels(),loc="upper center",ncol=3,bbox_to_anchor=(.5,1.02))
    save(fig,"04_inverse_reconstruction_grid")
    pd.DataFrame(rows).to_csv(path("results/inverse_inference_scorecard.csv"),index=False)
    path("results/scorecard.json").write_text(pd.DataFrame(rows).to_json(orient="records",indent=2))


if __name__ == "__main__":
    main()
