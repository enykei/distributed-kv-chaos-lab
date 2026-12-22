from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns

sns.set_theme(style="whitegrid", context="paper", font_scale=1.18,
              palette=["#126782", "#e76f51", "#259577", "#61499d"])
ROOT = Path("artifacts")


def path(name):
    target = ROOT / name
    target.parent.mkdir(parents=True, exist_ok=True)
    return target


def save(fig, name):
    fig.tight_layout(pad=1.6)
    fig.savefig(path("plots/"+name+".png"), dpi=155, bbox_inches="tight")
    plt.close(fig)
