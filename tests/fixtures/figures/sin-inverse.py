# An example: f(x) = sin(1/x) from -π to π, sampled no finer than the page can show near 0.
import numpy as np, matplotlib.pyplot as plt, jmdraw
u = np.linspace(1 / np.pi, 120, 6000)                  # uniform in 1/x: every oscillation gets the same number of points
fig, ax = plt.subplots(figsize=(6, 4))
for s in (1, -1):
    ax.plot(s / u, np.sin(s * u), color="C0", lw=1)
ax.set_xlim(-np.pi, np.pi); ax.set_title(r"$f(x) = \sin(1/x)$", fontsize=12); ax.set_xlabel("x", fontsize=11)
jmdraw.capture(fig, "sin(1/x) on [-π, π]")
