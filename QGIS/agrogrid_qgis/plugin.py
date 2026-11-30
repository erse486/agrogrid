from pathlib import Path

from qgis.PyQt.QtCore import QSignalBlocker, Qt
from qgis.PyQt.QtGui import QIcon
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction
from qgis.PyQt.QtWidgets import (
    QDockWidget, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSlider, QVBoxLayout, QWidget,
)
from qgis.core import QgsMapLayerProxyModel, QgsProject, QgsVectorLayer
from qgis.gui import QgsMapLayerComboBox

from .canvas import GridDragTool, GridOverlay
from .geometry import Field, Grid, apply_split, export_split, moved, transform


class AgroGridDock(QDockWidget):
    def __init__(self, iface):
        super().__init__("AgroGrid", iface.mainWindow())
        self.setObjectName("AgroGridQgisDock")
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.grid = None
        self.observed_layer = None
        self.previous_tool = None
        self.overlay = GridOverlay(self.canvas)
        self.drag_tool = GridDragTool(self.canvas, self)
        self.setMinimumWidth(300)
        self.build_ui()
        iface.currentLayerChanged.connect(self.active_layer_changed)
        self.visibilityChanged.connect(self.visibility_changed)
        self.layer_box.setLayer(iface.activeLayer())
        self.layer_changed(self.layer_box.currentLayer())

    def build_ui(self):
        body = QWidget()
        layout = QVBoxLayout(body)
        self.layer_box = QgsMapLayerComboBox()
        self.layer_box.setFilters(QgsMapLayerProxyModel.PolygonLayer)
        layout.addWidget(QLabel("Warstwa pól"))
        layout.addWidget(self.layer_box)
        self.layer_box.layerChanged.connect(self.layer_changed)
        self.load_button = QPushButton("Wczytaj zaznaczone pole")
        self.load_button.clicked.connect(self.load_field)
        layout.addWidget(self.load_button)
        self.edit_button = QPushButton("Włącz tryb edycji")
        self.edit_button.clicked.connect(self.start_editing)
        layout.addWidget(self.edit_button)
        self.field_label = QLabel("Zaznacz jedno pole narzędziem zaznaczania QGIS.")
        self.field_label.setWordWrap(True)
        layout.addWidget(self.field_label)

        self.controls = QWidget()
        controls_layout = QVBoxLayout(self.controls)
        controls_layout.setContentsMargins(0, 8, 0, 8)
        form = QFormLayout()
        self.area = QDoubleSpinBox()
        self.area.setDecimals(4)
        self.area.setRange(0.0001, 100000)
        self.area.setValue(1)
        self.area.setSuffix(" ha")
        self.area.setKeyboardTracking(False)
        form.addRow("Powierzchnia komórki", self.area)
        controls_layout.addLayout(form)
        self.angle_slider, self.angle = self.slider_row(controls_layout, "Kąt", 0, 1800, 0, 180, "°", 1)
        self.x_slider, self.offset_x = self.slider_row(controls_layout, "Przesunięcie X", -1000, 1000, -100, 100, "%", 1)
        self.y_slider, self.offset_y = self.slider_row(controls_layout, "Przesunięcie Y", -1000, 1000, -100, 100, "%", 1)
        self.offset_help = QLabel("Przesunięcie wzdłuż osi siatki. 100% to szerokość komórki.")
        self.offset_help.setWordWrap(True)
        controls_layout.addWidget(self.offset_help)
        self.drag_button = QPushButton("Przesuwaj siatkę na mapie")
        self.drag_button.setCheckable(True)
        self.drag_button.toggled.connect(self.toggle_drag)
        controls_layout.addWidget(self.drag_button)
        self.reset_button = QPushButton("Reset ustawienia siatki")
        self.reset_button.clicked.connect(self.reset_grid)
        controls_layout.addWidget(self.reset_button)
        self.preview_button = QPushButton("Podgląd podziału")
        self.preview_button.clicked.connect(self.preview)
        controls_layout.addWidget(self.preview_button)
        self.save_current = QPushButton("Zapisz w tej warstwie")
        self.save_current.clicked.connect(self.save_to_current)
        controls_layout.addWidget(self.save_current)
        self.save_new = QPushButton("Zapisz jako nową warstwę…")
        self.save_new.clicked.connect(self.save_to_new)
        controls_layout.addWidget(self.save_new)
        layout.addWidget(self.controls)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.status)
        layout.addStretch()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        self.setWidget(scroll)
        self.area.valueChanged.connect(self.parameters_changed)
        for value in (self.angle, self.offset_x, self.offset_y):
            value.valueChanged.connect(self.parameters_changed)

    def slider_row(self, parent, label, low, high, minimum, maximum, suffix, decimals):
        parent.addWidget(QLabel(label))
        row = QHBoxLayout()
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setRange(low, high)
        slider.setAccessibleName(label)
        number = QDoubleSpinBox()
        number.setRange(minimum, maximum)
        number.setDecimals(decimals)
        number.setSuffix(" " + suffix)
        number.setKeyboardTracking(False)
        number.setMinimumWidth(90)
        slider.valueChanged.connect(lambda value: number.setValue(value / 10))
        number.valueChanged.connect(lambda value: slider.setValue(round(value * 10)))
        row.addWidget(slider, 1)
        row.addWidget(number)
        parent.addLayout(row)
        return slider, number

    def active_layer_changed(self, layer):
        if isinstance(layer, QgsVectorLayer) and layer.geometryType() == 2:
            self.layer_box.setLayer(layer)

    def layer_changed(self, layer):
        if self.observed_layer is not None:
            try:
                for signal, slot in self.layer_signals(self.observed_layer):
                    signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass
        self.clear_field()
        self.observed_layer = layer
        if layer is not None:
            for signal, slot in self.layer_signals(layer):
                signal.connect(slot)
        self.sync_state()

    def layer_signals(self, layer):
        return ((layer.selectionChanged, self.selection_changed),
                (layer.editingStarted, self.sync_state),
                (layer.editingStopped, self.editing_stopped),
                (layer.geometryChanged, self.geometry_changed),
                (layer.attributeValueChanged, self.attribute_changed),
                (layer.willBeDeleted, self.layer_deleted))

    def layer_deleted(self):
        self.observed_layer = None
        self.clear_field()

    def selection_changed(self, *args):
        self.clear_field()
        self.sync_state()

    def geometry_changed(self, feature_id, *args):
        if self.grid and feature_id == self.grid.field.feature.id():
            self.clear_field()

    def attribute_changed(self, feature_id, *args):
        self.geometry_changed(feature_id)

    def editing_stopped(self):
        self.clear_field()
        self.sync_state()

    def sync_state(self, *args):
        layer = self.observed_layer
        editable = bool(layer and layer.isEditable())
        self.edit_button.setEnabled(bool(layer and not layer.readOnly() and not editable))
        self.load_button.setEnabled(bool(layer and layer.selectedFeatureCount() == 1))
        self.controls.setEnabled(bool(self.grid and editable))
        if not editable:
            self.stop_drag()

    def start_editing(self):
        layer = self.layer_box.currentLayer()
        if layer and not layer.isEditable() and not layer.startEditing():
            self.message("Warstwa nie pozwala włączyć edycji.")
        self.sync_state()

    def clear_field(self):
        self.stop_drag()
        self.grid = None
        self.overlay.set_grid(None)
        self.field_label.setText("Zaznacz jedno pole i kliknij Wczytaj zaznaczone pole.")
        self.controls.setEnabled(False)

    def load_field(self):
        try:
            field = Field.selected(self.layer_box.currentLayer())
            self.grid = Grid(field, self.area.value(), self.angle.value())
            self.parameters_changed()
            area = field.metric_geometry.area() / 10000
            self.field_label.setText(f"{field.layer.name()} · ID {field.feature.id()} · {area:.4f} ha")
            self.overlay.set_grid(self.grid, rebuild=True)
            self.sync_state()
            self.message("Dopasuj siatkę. Włącz tryb edycji, aby zmieniać ustawienia i dzielić pole."
                         if not field.layer.isEditable() else "Dopasuj siatkę suwakiem lub przeciągnij ją na mapie.")
        except (ValueError, RuntimeError) as error:
            self.message(str(error))

    def parameters_changed(self, *args):
        if not self.grid:
            return
        self.grid = Grid(self.grid.field, self.area.value(), self.angle.value(),
                         self.offset_x.value() * self.grid_size() / 100,
                         self.offset_y.value() * self.grid_size() / 100)
        self.overlay.set_grid(self.grid)
        try:
            self.grid.bounds()
            self.save_current.setEnabled(True)
            self.save_new.setEnabled(True)
            self.preview_button.setEnabled(True)
            self.message("Siatka gotowa. Podgląd obliczy dokładne granice stref.")
        except ValueError as error:
            self.save_current.setEnabled(False)
            self.save_new.setEnabled(False)
            self.preview_button.setEnabled(False)
            self.message(str(error))

    def grid_size(self):
        return (self.area.value() * 10000) ** 0.5

    def set_offsets(self, x, y):
        size = self.grid_size()
        for widget, slider, value in ((self.offset_x, self.x_slider, x), (self.offset_y, self.y_slider, y)):
            percentage = (value / size * 100 + 100) % 200 - 100
            block_number, block_slider = QSignalBlocker(widget), QSignalBlocker(slider)
            widget.setValue(percentage)
            slider.setValue(round(percentage * 10))
            del block_number, block_slider
        self.parameters_changed()

    def reset_grid(self):
        for number in (self.angle, self.offset_x, self.offset_y):
            number.setValue(0)

    def toggle_drag(self, enabled):
        if enabled and self.grid:
            self.previous_tool = self.canvas.mapTool()
            self.canvas.setMapTool(self.drag_tool)
        elif self.canvas.mapTool() == self.drag_tool:
            self.canvas.unsetMapTool(self.drag_tool)
            if self.previous_tool:
                self.canvas.setMapTool(self.previous_tool)
            self.previous_tool = None

    def stop_drag(self):
        if hasattr(self, "drag_button"):
            self.drag_button.setChecked(False)

    def calculate(self):
        if not self.grid or not self.grid.field.layer.isEditable():
            raise ValueError("Wczytaj pole i włącz edycję warstwy.")
        self.grid.field.check_current()
        return self.grid.pieces()

    def preview(self):
        try:
            pieces = self.calculate()
            to_metric = transform(self.grid.field.layer.crs(), self.grid.field.metric_crs)
            areas = [moved(piece, to_metric).area() / 10000 for piece in pieces]
            self.message(f"Strefy: {len(pieces)} · razem {sum(areas):.4f} ha\n"
                         f"Najmniejsza: {min(areas):.4f} ha · największa: {max(areas):.4f} ha")
        except (ValueError, RuntimeError) as error:
            self.message(str(error))

    def save_to_current(self):
        try:
            pieces = self.calculate()
            field = self.grid.field
            # Geometry/selection signals invalidate the preview while edits are applied.
            count = len(apply_split(field, pieces))
            self.clear_field()
            self.message(f"Podzielono na {count} stref. Zapisz edycje warstwy przyciskiem dyskietki QGIS. "
                         "Edycja → Cofnij przywraca pole jednym krokiem.")
        except (ValueError, RuntimeError) as error:
            self.message(str(error))

    def save_to_new(self):
        try:
            pieces = self.calculate()
            filename, _ = QFileDialog.getSaveFileName(self, "Nowa warstwa AgroGrid", "strefy.gpkg", "GeoPackage (*.gpkg)")
            if not filename:
                return
            if not filename.lower().endswith(".gpkg"):
                filename += ".gpkg"
            layer = export_split(self.grid.field, pieces, filename)
            QgsProject.instance().addMapLayer(layer)
            self.message(f"Zapisano {len(pieces)} stref w nowej warstwie {layer.name()}.")
        except (ValueError, RuntimeError, OSError) as error:
            self.message(str(error))

    def message(self, text):
        self.status.setText(text)

    def visibility_changed(self, visible):
        if not visible:
            self.stop_drag()
        self.overlay.setVisible(visible)

    def release(self):
        self.stop_drag()
        self.iface.currentLayerChanged.disconnect(self.active_layer_changed)
        self.layer_changed(None)
        self.overlay.release()
        self.deleteLater()


class AgroGridPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dock = None

    def initGui(self):
        icon = QIcon(str(Path(__file__).with_name("icon.svg")))
        self.action = QAction(icon, "AgroGrid — podziel pole siatką", self.iface.mainWindow())
        self.action.triggered.connect(self.show_panel)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToVectorMenu("AgroGrid", self.action)

    def show_panel(self):
        if self.dock is None:
            self.dock = AgroGridDock(self.iface)
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.dock)
        self.dock.show()
        self.dock.raise_()

    def unload(self):
        if self.dock:
            self.iface.removeDockWidget(self.dock)
            self.dock.release()
            self.dock = None
        if self.action:
            self.iface.removeToolBarIcon(self.action)
            self.iface.removePluginVectorMenu("AgroGrid", self.action)
            self.action.deleteLater()
            self.action = None
