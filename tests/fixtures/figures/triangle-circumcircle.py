# An example: a triangle with a circle through its three vertices.
import numpy as np, jmdraw
A, B, C = (0, 0), (4, 0), (1.2, 2.6)
d = jmdraw.Drawing().polygon([A, B, C])
o, r = jmdraw.circumcircle(A, B, C)
d.circle(o, r, "blue").dot(o, 0.04, "blue").label_near("O", o, 0.3, away_from=(o[0], o[1] + 1), colour="blue")
g = np.mean([A, B, C], axis=0)
for p, n in ((A, "A"), (B, "B"), (C, "C")):
    d.dot(p, 0.05).label_near(n, p, 0.3, away_from=g)
d.write(caption="Triangle ABC and its circumcircle, centre O")
