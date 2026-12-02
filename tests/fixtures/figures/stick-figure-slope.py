# An example: a stick figure on an inclined slope, with the forces of wind and gravity.
import math, numpy as np, jmdraw
th = math.radians(25)
u = np.array([math.cos(th), math.sin(th)]); n = np.array([-math.sin(th), math.cos(th)])
d = jmdraw.Drawing()
d.polygon([(0, 0), 6 * u, (6 * u[0], 0)])
d.arc((0, 0), 0.9, 0, th).label(r"\theta", (1.25, 0.22), 0.25)
f = jmdraw.stick_figure(d, 3.2 * u, 1.6)
cm = f["centre_of_mass"]
d.arrow(cm, cm + (0, -1.3), "red", head=0.2).label("mg", cm + (0.15, -1.2), 0.25, "red", anchor="w")
d.arrow(cm + (-1.7, 0.1), cm + (-0.25, 0.1), "blue", head=0.2).label("wind", cm + (-1.7, 0.35), 0.25, "blue", anchor="sw")
d.write(caption="A stick figure on a slope at angle θ: gravity mg and the wind acting on it")
