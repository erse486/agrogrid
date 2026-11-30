"""Lightweight painter preview. No polygon intersections during grid gestures."""
import math

from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QPainterPath, QPen, QPolygonF
from qgis.core import QgsPointXY
from qgis.gui import QgsMapCanvasItem, QgsMapTool

from .geometry import moved, transform


class GridOverlay(QgsMapCanvasItem):
    def __init__(self, canvas):
        super().__init__(canvas)
        self.canvas = canvas
        self.grid = None
        self.outline = QPainterPath()
        self.basis = None
        self.setZValue(1000)
        canvas.extentsChanged.connect(self.updatePosition)
        canvas.rotationChanged.connect(self.updatePosition)
        canvas.destinationCrsChanged.connect(self.updatePosition)

    def release(self):
        for signal in (self.canvas.extentsChanged, self.canvas.rotationChanged,
                       self.canvas.destinationCrsChanged):
            signal.disconnect(self.updatePosition)
        self.canvas.scene().removeItem(self)

    def set_grid(self, grid, rebuild=False):
        if self.grid is None or grid is None or grid.field is not self.grid.field:
            rebuild = True
        self.grid = grid
        if rebuild:
            self.updatePosition()
        self.update()

    def updatePosition(self, *args):
        self.prepareGeometryChange()
        self.setPos(0, 0)
        self.outline = QPainterPath()
        self.basis = None
        if self.grid is None:
            self.update()
            return
        field = self.grid.field
        destination = self.canvas.mapSettings().destinationCrs()
        operation = transform(field.metric_crs, destination)
        origin = self.toCanvasCoordinates(operation.transform(field.center))
        # A long enough baseline avoids roundoff at extreme map zoom levels.
        step = max(100.0, self.grid.size)
        horizontal = self.toCanvasCoordinates(operation.transform(
            QgsPointXY(field.center.x() + step, field.center.y())))
        vertical = self.toCanvasCoordinates(operation.transform(
            QgsPointXY(field.center.x(), field.center.y() + step)))
        self.basis = (origin, (horizontal - origin) / step, (vertical - origin) / step)
        geometry = moved(field.feature.geometry(), transform(field.layer.crs(), destination))
        polygons = geometry.asMultiPolygon() if geometry.isMultipart() else [geometry.asPolygon()]
        self.outline.setFillRule(Qt.FillRule.OddEvenFill)
        for polygon in polygons:
            for ring in polygon:
                self.outline.addPolygon(QPolygonF([self.toCanvasCoordinates(point) for point in ring]))
                self.outline.closeSubpath()
        self.update()

    def boundingRect(self):
        return QRectF(0, 0, self.canvas.width(), self.canvas.height())

    def screen_point(self, x, y):
        origin, horizontal, vertical = self.basis
        cosine = math.cos(math.radians(self.grid.angle))
        sine = math.sin(math.radians(self.grid.angle))
        mx, my = cosine * x - sine * y, sine * x + cosine * y
        return origin + horizontal * mx + vertical * my

    def grid_delta(self, dx, dy):
        _, horizontal, vertical = self.basis
        determinant = horizontal.x() * vertical.y() - horizontal.y() * vertical.x()
        if abs(determinant) < 1e-20:
            raise ValueError("Nie można przesunąć siatki przy tej skali mapy.")
        mx = (dx * vertical.y() - dy * vertical.x()) / determinant
        my = (dy * horizontal.x() - dx * horizontal.y()) / determinant
        cosine = math.cos(math.radians(self.grid.angle))
        sine = math.sin(math.radians(self.grid.angle))
        return cosine * mx + sine * my, -sine * mx + cosine * my

    def paint(self, painter, option, widget=None):
        if self.grid is None or self.basis is None:
            return
        try:
            west, east, south, north = self.grid.bounds()
        except ValueError:
            return
        painter.save()
        try:
            painter.setBrush(QColor(20, 86, 72, 22))
            border = QPen(QColor("#145648"), 2)
            border.setCosmetic(True)
            painter.setPen(border)
            painter.drawPath(self.outline)
            painter.setClipPath(self.outline)
            grid_pen = QPen(QColor("#14825e"), 1.5)
            grid_pen.setCosmetic(True)
            painter.setPen(grid_pen)
            size = self.grid.size
            x0, x1 = west * size + self.grid.offset_x, east * size + self.grid.offset_x
            y0, y1 = south * size + self.grid.offset_y, north * size + self.grid.offset_y
            for col in range(west, east + 1):
                x = col * size + self.grid.offset_x
                painter.drawLine(self.screen_point(x, y0), self.screen_point(x, y1))
            for row in range(south, north + 1):
                y = row * size + self.grid.offset_y
                painter.drawLine(self.screen_point(x0, y), self.screen_point(x1, y))
        finally:
            painter.restore()


class GridDragTool(QgsMapTool):
    def __init__(self, canvas, dock):
        super().__init__(canvas)
        self.dock = dock
        self.start = None
        self.initial = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def canvasPressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.dock.grid:
            self.start = QPointF(event.pos())
            self.initial = (self.dock.grid.offset_x, self.dock.grid.offset_y)

    def canvasMoveEvent(self, event):
        if self.start is None:
            return
        try:
            delta = QPointF(event.pos()) - self.start
            x, y = self.dock.overlay.grid_delta(delta.x(), delta.y())
            self.dock.set_offsets(self.initial[0] + x, self.initial[1] + y)
        except (ValueError, RuntimeError) as error:
            self.dock.message(str(error))
            self.start = None

    def canvasReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.canvasMoveEvent(event)
            self.start = None

    def deactivate(self):
        self.start = None
        super().deactivate()
