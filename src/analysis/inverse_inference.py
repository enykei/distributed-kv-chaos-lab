"""Fit the observable signals. This module has no access to scenario definitions."""
import json
import math
from pathlib import Path
import numpy as np
import pandas as pd
from scipy.fft import rfft, rfftfreq
from scipy.optimize import curve_fit
from src.analysis.report import path


def spectral(y):
    centered = y-y.mean()
    spectrum = rfft(centered)
    amp = 2*abs(spectrum)/len(y)
    freq = rfftfreq(len(y))
    order = np.argsort(-amp[1:])+1
    return [dict(f=float(freq[i]), A=float(amp[i]),
                 phi=float(np.angle(spectrum[i]*1j))) for i in order[:4] if amp[i]>1e-7]


def changes(y, offset=0, depth=3):
    """Binary segmentation using variance-normalized CUSUM."""
    if depth == 0 or len(y)<5 or np.ptp(y)<1e-8:
        return []
    k = np.arange(2,len(y)-1)
    score = abs(np.cumsum(y-y.mean())[k-1])/np.sqrt(k*(len(y)-k)/len(y))
    split = int(k[score.argmax()])
    if score.max() < 1.7*np.std(y):
        return []
    return (changes(y[:split],offset,depth-1)+
            [dict(t=offset+split,delta=float(y[split:].mean()-y[:split].mean()))]+
            changes(y[split:],offset+split,depth-1))


def select(signal, channel):
    y = np.asarray(signal,dtype=float)
    n = len(y)
    t = np.arange(n,dtype=float)
    peaks = spectral(y)
    points = changes(y)
    noise = dict(arrival=.35, delay=2., loss=.008, partition=.01, error=.01)[channel]
    best = {"bic":math.inf}

    def consider(name, predicted, params, count):
        mse = np.mean((y-predicted)**2)
        bic = n*math.log(noise**2+mse)+count*math.log(n)
        if bic < best["bic"]:
            best.update(model=name,bic=bic,parameters=params,curve=predicted.tolist())

    consider("constant",np.full(n,y.mean()),dict(base=y.mean()),1)
    if np.std(y) <= noise:
        return dict(best,spectrum=peaks,changes=points)
    columns = [np.ones(n)]
    for i,peak in enumerate(peaks[:2]):
        angular = 2*np.pi*peak["f"]*t
        columns.extend([np.sin(angular),np.cos(angular)])
        matrix = np.stack(columns,axis=1)
        beta = np.linalg.lstsq(matrix,y,rcond=None)[0]
        waves = [dict(f=peaks[j]["f"], A=np.hypot(a,b), phi=np.arctan2(b,a))
                 for j,(a,b) in enumerate(zip(beta[1::2],beta[2::2]))]
        consider("sine" if i==0 else "dual_sine",matrix@beta,
                 dict(base=beta[0],waves=waves),1+3*len(waves))

    def box(mask, name, args, count):
        if mask.all() or not mask.any():
            return
        base = y[~mask].mean()
        height = y[mask].mean()-base
        consider(name,base+height*mask,dict(base=base,height=height,**args),count)

    for start in range(n-2):
        if start:
            box(t>=start,"step",dict(start=start),3)
            for end in range(start+2,n):
                box((t>=start)&(t<end),"box",dict(start=start,end=end),4)
        u = np.maximum(t-start,0)
        matrix = np.column_stack([np.ones(n),u])
        base,slope = np.linalg.lstsq(matrix,y,rcond=None)[0]
        consider("ramp",base+slope*u,dict(base=base,m=slope,start=start),3)
        for point in points:
            jump = t>=point["t"]
            matrix = np.column_stack([np.ones(n),u,jump])
            b,m,h = np.linalg.lstsq(matrix,y,rcond=None)[0]
            consider("ramp_step",b+m*u+h*jump,
                     dict(base=b,m=m,start=start,height=h,jump=point["t"]),5)

    if channel == "delay":
        for period in range(3,n//2+1):
            for width in range(1,period):
                box(t%period<width,"pulse",dict(period=period,width=width),4)
        for start in range(n-5):
            def growth(x, base, d, k):
                return base+d*np.exp(k*np.maximum(x-start,0))*(x>=start)
            initial = max(0.,np.percentile(y,10))
            for k0 in (.04,-.1):
                try:
                    coeff,_ = curve_fit(growth,t,y,p0=[initial,max(1,y[start]-initial),k0],
                        bounds=([0,0,-1],[y.max()+1,2*y.max()+1,.4]),max_nfev=600)
                except (ValueError, RuntimeError):
                    continue
                b,d,k = coeff
                consider("exponential",growth(t,*coeff),dict(base=b,d=d,k=k,start=start),4)
    return dict(best,spectrum=peaks,changes=points)


def estimate(frame):
    if not np.array_equal(frame.timestamp,np.arange(len(frame))):
        raise ValueError("expected contiguous one-second telemetry")
    # Under all-three quorum with independent drops, P(success) = (1-p)^3.
    error = frame.error_rate.to_numpy()
    timeout = frame.timeout_rate.to_numpy()
    delay = frame.p50_ms.interpolate(limit_direction="both").to_numpy()
    if not np.isfinite(delay).all():
        raise ValueError("missing all latency observations")
    loss = 1-np.cbrt(np.clip(1-error+timeout,0,1))
    channels = dict(arrival=frame.arrival_rate.to_numpy(), delay=delay,
                    partition=timeout, loss=loss, error=error)
    return {name:select(series,name) for name,series in channels.items()}


def main():
    files = sorted(Path("artifacts/telemetry").glob("scenario_*.csv"))
    if not files:
        raise FileNotFoundError("run chaos before inference")
    estimates = {file.stem:estimate(pd.read_csv(file)) for file in files}
    path("results/estimates.json").write_text(json.dumps(estimates,indent=2,allow_nan=False))


if __name__ == "__main__":
    main()

