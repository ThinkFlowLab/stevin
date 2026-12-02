# An example: three orthogonal cylinders of unit radius and their intersection.
import jmdraw_solid as js
r = js.render(js.Intersection(js.Cylinder("x"), js.Cylinder("y"), js.Cylinder("z")), js.Camera(azimuth=35, elevation=25))
r.axes(length=1.6)
r.drawing.write(caption="The intersection of three orthogonal unit cylinders (the Steinmetz solid)")
