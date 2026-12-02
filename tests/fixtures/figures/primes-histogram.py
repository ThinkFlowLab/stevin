# An example: a bar histogram of the primes against the line x/log(x).
import numpy as np, matplotlib.pyplot as plt, jmdraw
from sympy import primepi
xs = np.arange(500, 10001, 500)
fig, ax = plt.subplots(figsize=(6, 4))
ax.bar(xs, [int(primepi(int(x))) for x in xs], width=400, color="C0", edgecolor="C0", label=r"$\pi(x)$")
x = np.linspace(2, 10000, 400)
ax.plot(x, x / np.log(x), color="red", label=r"$x/\log x$")
ax.set_xlabel("x", fontsize=11); ax.legend(fontsize=11)
jmdraw.capture(fig, "π(x) in bars of 500 against x/log x, for x ≤ 10^4")
