# An example: a pyramid on top of a sphere.
import jmdraw_solid as js
scene = js.Union(js.Sphere((0, 0, 0), 1), js.Pyramid((0, 0, 0.8), side=1.2, height=1.2))
js.render(scene, js.Camera(azimuth=30, elevation=15)).drawing.write(caption="A square pyramid standing on a unit sphere")
