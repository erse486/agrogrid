"""Run with QGIS Python, including an actual Qt dock and editable GeoPackage."""
import math
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.PyQt.QtCore import QObject, QPointF, Qt, pyqtSignal
from qgis.PyQt.QtGui import QFont, QFontDatabase, QImage, QPainter
from qgis.PyQt.QtWidgets import QMainWindow
from qgis.core import (
    Qgis, QgsApplication, QgsCoordinateReferenceSystem, QgsDefaultValue,
    QgsFeature, QgsFieldConstraints, QgsGeometry, QgsPointXY, QgsProject,
    QgsVectorLayer,
)
from qgis.gui import QgsMapCanvas, QgsMapToolPan
from agrogrid_qgis.geometry import Field, Grid, apply_split, export_split, moved, transform
from agrogrid_qgis.plugin import AgroGridPlugin

app = QgsApplication([], False)
app.initQgis()
font_path = Path("C:/Windows/Fonts/segoeui.ttf")
if font_path.exists():
    QFontDatabase.addApplicationFont(str(font_path))
    app.setFont(QFont("Segoe UI", 10))
print("QGIS", Qgis.QGIS_VERSION, flush=True)
scenarios = 0


def layer_for(wkt, crs="EPSG:32633", multi=False):
    layer = QgsVectorLayer(("MultiPolygon" if multi else "Polygon") +
                           "?crs=" + crs + "&field=name:string&field=code:string", "Pole", "memory")
    feature = QgsFeature(layer.fields())
    feature.setAttributes(["Pole testowe", "test"])
    feature.setGeometry(QgsGeometry.fromWkt(wkt))
    assert layer.dataProvider().addFeatures([feature])[0]
    layer.updateExtents()
    layer.selectByIds([next(layer.getFeatures()).id()])
    return layer


def rejected(callback, match):
    try:
        callback()
    except ValueError as error:
        assert match in str(error), str(error)
    else:
        raise AssertionError("Expected rejection: " + match)


base = "POLYGON((500000 5900000,500400 5900000,500400 5900300,500000 5900300,500000 5900000))"
hole = "POLYGON((500000 5900000,500400 5900000,500400 5900300,500000 5900300,500000 5900000),(500100 5900100,500200 5900100,500200 5900200,500100 5900200,500100 5900100))"
irregular = "POLYGON((500000 5900000,500500 5900000,500400 5900100,500500 5900200,500250 5900350,500000 5900300,500000 5900000))"
multi = "MULTIPOLYGON(((500000 5900000,500150 5900000,500150 5900150,500000 5900150,500000 5900000)),((500250 5900200,500400 5900200,500400 5900300,500250 5900300,500250 5900200)))"
for wkt in (base, hole, irregular, multi):
    for angle in (0, 27, 90, 179.5):
        for area in (0.25, 1, 3):
            layer = layer_for(wkt, multi=wkt.startswith("MULTI"))
            field = Field.selected(layer)
            grid = Grid(field, area, angle, 21, -32)
            parts = grid.pieces()
            difference = field.feature.geometry().symDifference(QgsGeometry.unaryUnion(parts)).area()
            assert difference <= field.feature.geometry().area() * 1e-8
            layer.startEditing()
            ids = apply_split(field, parts)
            assert layer.featureCount() == len(parts)
            assert layer.getFeature(field.feature.id()).geometry().isTopologicallyEqual(parts[0])
            layer.undoStack().undo()
            assert layer.featureCount() == 1
            assert layer.getFeature(field.feature.id()).geometry().isTopologicallyEqual(field.feature.geometry())
            layer.rollBack()
            scenarios += 1
print("PASS", scenarios, "geometry / edit / undo scenarios", flush=True)

# Geographic and national projected inputs, preserving their original boundaries.
for crs in ("EPSG:4326", "EPSG:2180", "EPSG:3857"):
    source = QgsGeometry.fromWkt(base)
    projected = moved(source, transform(QgsCoordinateReferenceSystem("EPSG:32633"), QgsCoordinateReferenceSystem(crs)))
    layer = layer_for(projected.asWkt(17), crs)
    field = Field.selected(layer)
    pieces = Grid(field, 1, 37, 15, 20).pieces()
    assert field.feature.geometry().symDifference(QgsGeometry.unaryUnion(pieces)).area() < field.feature.geometry().area() * 1e-8
    scenarios += 1
print("PASS alternate CRS", flush=True)

layer = layer_for(base)
field = Field.selected(layer)
pieces = Grid(field, 1, 27).pieces()
rejected(lambda: apply_split(field, pieces), "tryb edycji")
rejected(lambda: Grid(field, 0.0001, 45).pieces(), "4096")
layer.startEditing()
layer.changeAttributeValue(field.feature.id(), 0, "zmieniono")
rejected(lambda: apply_split(field, pieces), "zmieniło")
layer.rollBack()
layer.selectAll()
field = Field.selected(layer)
layer.startEditing()
# Existing, unrelated edits survive both successful undo and failed additions.
other = QgsFeature(layer.fields())
other.setAttributes(["inne pole", "other"])
other_geometry = QgsGeometry.fromWkt(base)
other_geometry.translate(1000, 0)
other.setGeometry(other_geometry)
assert layer.addFeature(other)
original_add = layer.addFeature
count = [0]


def fail_second(feature):
    count[0] += 1
    return original_add(feature) if count[0] < 2 else False


with patch.object(layer, "addFeature", side_effect=fail_second):
    rejected(lambda: apply_split(field, pieces), "odrzuciła nową")
assert layer.featureCount() == 2
assert layer.getFeature(field.feature.id()).geometry().isTopologicallyEqual(field.feature.geometry())
assert layer.getFeature(other.id()).isValid()
layer.rollBack()
layer.selectAll()
field = Field.selected(layer)
layer.startEditing()
layer.setDefaultValueDefinition(1, QgsDefaultValue("uuid()"))
layer.setFieldConstraint(1, QgsFieldConstraints.ConstraintUnique, QgsFieldConstraints.ConstraintStrengthHard)
ids = apply_split(field, pieces)
assert len(set(feature["code"] for feature in layer.getFeatures())) == len(pieces)
layer.rollBack()
print("PASS stale field, cell limit, partial edit rollback, unrelated edits, unique defaults", flush=True)

with TemporaryDirectory() as temporary:
    layer = layer_for(base)
    layer.startEditing()
    field = Field.selected(layer)
    pieces = Grid(field, 1, 27).pieces()
    filename = str(Path(temporary) / "wynik.gpkg")
    result = export_split(field, pieces, filename)
    assert result.featureCount() == len(pieces)
    assert layer.featureCount() == 1
    rejected(lambda: export_split(field, pieces, filename), "nową nazwę")
    result.selectAll()
    original_field = next(result.getFeatures())
    result.selectByIds([original_field.id()])
    result.startEditing()
    saved_field = Field.selected(result)
    split = Grid(saved_field, 0.1, 13).pieces()
    ids = apply_split(saved_field, split)
    assert result.commitChanges(), result.commitErrors()
    reopened = QgsVectorLayer(filename + "|layername=strefy", "odczyt", "ogr")
    assert reopened.featureCount() == len(pieces) + len(split) - 1
    assert reopened.isValid()
    del reopened, saved_field, result
    layer.rollBack()
print("PASS GeoPackage write / reopen / split / commit / primary keys", flush=True)


class Interface(QObject):
    currentLayerChanged = pyqtSignal(object)

    def __init__(self, layer):
        super().__init__()
        self.window = QMainWindow()
        self.canvas = QgsMapCanvas(self.window)
        self.window.setCentralWidget(self.canvas)
        self.window.resize(1000, 700)
        self.layer = layer
        self.canvas.setDestinationCrs(layer.crs())
        self.canvas.setLayers([layer])
        box = layer.extent()
        box.scale(1.3)
        self.canvas.setExtent(box)
        self.toolbar_actions = []

    def mainWindow(self): return self.window
    def mapCanvas(self): return self.canvas
    def activeLayer(self): return self.layer
    def addToolBarIcon(self, action): self.toolbar_actions.append(action)
    def removeToolBarIcon(self, action): self.toolbar_actions.remove(action)
    def addPluginToVectorMenu(self, *args): pass
    def removePluginVectorMenu(self, *args): pass
    def addDockWidget(self, side, dock): self.window.addDockWidget(side, dock)
    def removeDockWidget(self, dock): self.window.removeDockWidget(dock)


layer = layer_for(base)
QgsProject.instance().addMapLayer(layer)
iface = Interface(layer)
iface.window.show()
app.processEvents()
plugin = AgroGridPlugin(iface)
plugin.initGui()
assert len(iface.toolbar_actions) == 1
plugin.action.trigger()
app.processEvents()
dock = plugin.dock
dock.load_button.click()
assert dock.grid and not dock.controls.isEnabled()
dock.edit_button.click()
assert layer.isEditable() and dock.controls.isEnabled()
for angle in (0, 27, 90, 180):
    dock.angle.setValue(angle)
    for shift in (-80, -20, 0, 37, 90):
        dock.offset_x.setValue(shift)
        dock.offset_y.setValue(-shift)
        image = QImage(1000, 700, QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        dock.overlay.paint(painter, None)
        painter.end()
        assert not image.isNull()
pan = QgsMapToolPan(iface.canvas)
iface.canvas.setMapTool(pan)
dock.drag_button.click()
assert iface.canvas.mapTool() == dock.drag_tool
def event_at(x, y):
    return SimpleNamespace(button=lambda: Qt.MouseButton.LeftButton, pos=lambda: QPointF(x, y))


start_offsets = (dock.grid.offset_x, dock.grid.offset_y)
dock.drag_tool.canvasPressEvent(event_at(100, 100))
with patch("agrogrid_qgis.canvas.transform", side_effect=AssertionError("Reprojection during gesture")):
    for step in range(1, 81):
        dock.drag_tool.canvasMoveEvent(event_at(100 + step, 100 + step / 2))
        dock.angle.setValue(step)
dock.drag_tool.canvasReleaseEvent(event_at(180, 140))
assert start_offsets != (dock.grid.offset_x, dock.grid.offset_y)
dock.drag_button.click()
assert iface.canvas.mapTool() == pan
dock.preview_button.click()
assert "Strefy:" in dock.status.text(), dock.status.text()
if os.environ.get("AGROGRID_SCREENSHOT"):
    app.processEvents()
    iface.window.grab().save(os.environ["AGROGRID_SCREENSHOT"])
dock.save_current.click()
assert "Podzielono" in dock.status.text(), dock.status.text()
assert layer.featureCount() > 1
layer.undoStack().undo()
assert layer.featureCount() == 1
plugin.unload()
assert not iface.toolbar_actions
iface.window.close()
QgsProject.instance().removeAllMapLayers()
print("PASS plugin entry point / dock / paint / sliders / map tool / save / unload", flush=True)
print("PASS 80 mouse moves and rotations without coordinate transforms", flush=True)
print("ALL CHECKS PASSED", flush=True)
