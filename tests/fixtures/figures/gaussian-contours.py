# An example: a contour plot of exp(-x^2-y^2) - exp(-(x-1)^2-(y-1)^2).
import numpy as np, matplotlib.pyplot as plt, jmdraw
g = np.linspace(-2, 3, 200)
X, Y = np.meshgrid(g, g)
Z = np.exp(-X**2 - Y**2) - np.exp(-(X - 1)**2 - (Y - 1)**2)
fig, ax = plt.subplots(figsize=(5, 5))
cs = ax.contour(X, Y, Z, levels=[-0.7, -0.5, -0.3, -0.1, 0.1, 0.3, 0.5, 0.7], cmap="RdBu")
ax.clabel(cs, fontsize=9); ax.set_aspect("equal")
ax.set_title(r"$e^{-x^2-y^2} - e^{-(x-1)^2-(y-1)^2}$", fontsize=12)
jmdraw.capture(fig, "Contours of exp(-x²-y²) - exp(-(x-1)²-(y-1)²)")
