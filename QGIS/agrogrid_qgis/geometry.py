"""Grid geometry and reversible layer edits. All coordinates are explicitly typed by CRS."""
import math
import os
from dataclasses import dataclass

from osgeo import ogr

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature,
    QgsFieldConstraints, QgsGeometry, QgsPointXY, QgsProject,
    QgsVectorFileWriter, QgsVectorLayer, QgsVectorLayerUtils, QgsWkbTypes,
)

MAX_CELLS = 4096


def transform(source, target):
    return QgsCoordinateTransform(source, target, QgsProject.instance().transformContext())


def moved(geometry, operation):
    result = QgsGeometry(geometry)
    result.transform(operation)
    return result


def require(condition, message):
    if not condition:
        raise ValueError(message)


@dataclass
class Field:
    layer: object
    feature: object
    metric_crs: object
    metric_geometry: object
    center: object

    @classmethod
    def selected(cls, layer):
        require(isinstance(layer, QgsVectorLayer) and layer.isValid(), "Wybierz warstwę wektorową.")
        require(layer.selectedFeatureCount() == 1, "Zaznacz dokładnie jedno pole w wybranej warstwie.")
        require(layer.wkbType() in (QgsWkbTypes.Polygon, QgsWkbTypes.MultiPolygon),
                "Wymagana jest warstwa Polygon lub MultiPolygon 2D.")
        require(layer.crs().isValid(), "Warstwa nie ma poprawnego układu współrzędnych.")
        feature = next(layer.getSelectedFeatures())
        geometry = feature.geometry()
        require(not geometry.isEmpty() and geometry.isGeosValid() and geometry.area() > 0,
                "Najpierw napraw geometrię wybranego pola.")
        lonlat = transform(layer.crs(), QgsCoordinateReferenceSystem("EPSG:4326")).transform(
            geometry.pointOnSurface().asPoint())
        if lonlat.y() >= 84:
            epsg = 32661
        elif lonlat.y() < -80:
            epsg = 32761
        else:
            zone = max(1, min(60, int((lonlat.x() + 180) / 6) + 1))
            epsg = (32600 if lonlat.y() >= 0 else 32700) + zone
        crs = QgsCoordinateReferenceSystem.fromEpsgId(epsg)
        metric = moved(geometry, transform(layer.crs(), crs))
        box = metric.boundingBox()
        require(box.width() < 200000 and box.height() < 200000,
                "Obrys przekracza 200 km. Wybierz pojedyncze pole.")
        return cls(layer, QgsFeature(feature), crs, metric, box.center())

    def check_current(self):
        current = self.layer.getFeature(self.feature.id())
        require(current.isValid() and current.geometry().equals(self.feature.geometry())
                and current.attributes() == self.feature.attributes(),
                "Pole zmieniło się od wyboru. Wczytaj zaznaczone pole ponownie.")
        require(self.layer.selectedFeatureIds() == [self.feature.id()],
                "Zaznaczenie się zmieniło. Wczytaj wybrane pole ponownie.")


@dataclass
class Grid:
    field: Field
    hectares: float
    angle: float
    offset_x: float = 0
    offset_y: float = 0

    @property
    def size(self):
        return math.sqrt(self.hectares * 10000)

    def point(self, x, y):
        cosine = math.cos(math.radians(self.angle))
        sine = math.sin(math.radians(self.angle))
        return QgsPointXY(self.field.center.x() + cosine * x - sine * y,
                          self.field.center.y() + sine * x + cosine * y)

    def bounds(self):
        require(math.isfinite(self.hectares) and self.hectares > 0, "Podaj dodatnią powierzchnię komórki.")
        require(all(math.isfinite(v) for v in (self.angle, self.offset_x, self.offset_y)),
                "Parametry siatki muszą być liczbami.")
        box = self.field.metric_geometry.boundingBox()
        cosine, sine = math.cos(math.radians(self.angle)), math.sin(math.radians(self.angle))
        corners = [(x - self.field.center.x(), y - self.field.center.y())
                   for x in (box.xMinimum(), box.xMaximum())
                   for y in (box.yMinimum(), box.yMaximum())]
        xs = [cosine * x + sine * y for x, y in corners]
        ys = [-sine * x + cosine * y for x, y in corners]
        west = math.floor((min(xs) - self.offset_x) / self.size) - 1
        east = math.ceil((max(xs) - self.offset_x) / self.size) + 1
        south = math.floor((min(ys) - self.offset_y) / self.size) - 1
        north = math.ceil((max(ys) - self.offset_y) / self.size) + 1
        require((east - west) * (north - south) <= MAX_CELLS,
                "Siatka przekracza 4096 komórek. Zwiększ powierzchnię komórki.")
        return west, east, south, north

    def pieces(self):
        """Intersect in the source CRS so the original boundary stays exact."""
        west, east, south, north = self.bounds()
        to_source = transform(self.field.metric_crs, self.field.layer.crs())
        to_metric = transform(self.field.layer.crs(), self.field.metric_crs)
        source = self.field.feature.geometry()
        tolerance = source.area() * 1e-8
        vertices = {}

        def vertex(x, y):
            key = (x, y)
            if key not in vertices:
                vertices[key] = to_source.transform(self.point(
                    x * self.size / 4 + self.offset_x, y * self.size / 4 + self.offset_y))
            return vertices[key]

        pieces = []
        for row in range(south, north):
            for col in range(west, east):
                # Identical shared edge vertices in both cells, including geographic layers.
                x, y = col * 4, row * 4
                ring = ([vertex(x + n, y) for n in range(4)]
                        + [vertex(x + 4, y + n) for n in range(4)]
                        + [vertex(x + 4 - n, y + 4) for n in range(4)]
                        + [vertex(x, y + 4 - n) for n in range(4)])
                ring.append(ring[0])
                intersection = source.intersection(QgsGeometry.fromPolygonXY([ring]))
                require(not intersection.lastError(), "Błąd przecięcia geometrii: " + intersection.lastError())
                for part in intersection.asGeometryCollection():
                    if part.type() != QgsWkbTypes.PolygonGeometry or part.area() <= 0:
                        continue
                    require(part.isGeosValid(), "Podział utworzył niepoprawną geometrię.")
                    pieces.append(part)
        require(len(pieces) > 1, "Siatka nie dzieli pola. Zmień rozmiar lub położenie.")
        union = QgsGeometry.unaryUnion(pieces)
        require(not union.isEmpty() and not union.lastError(), "Nie udało się sprawdzić pokrycia pola.")
        difference = source.symDifference(union)
        require(not difference.lastError() and difference.area() <= tolerance
                and abs(sum(part.area() for part in pieces) - union.area()) <= tolerance,
                "Kontrola wykryła luki, nakładki lub zmianę obrysu pola.")
        pieces.sort(key=lambda part: moved(part, to_metric).area(), reverse=True)
        return pieces


def compatible(geometry, layer):
    result = QgsGeometry(geometry)
    if QgsWkbTypes.isMultiType(layer.wkbType()):
        result.convertToMultiType()
    return result


def apply_split(field, pieces):
    """One undo command in the caller's edit buffer, no provider commit."""
    layer = field.layer
    field.check_current()
    require(layer.isEditable(), "Włącz tryb edycji wybranej warstwy.")
    require(len(pieces) > 1, "Brak podziału do zapisania.")
    require(not layer.isEditCommandActive(), "Najpierw zakończ bieżącą operację edycji.")
    attributes = {i: value for i, value in enumerate(field.feature.attributes())
                  if i not in layer.primaryKeyAttributes()
                  and not layer.defaultValueDefinition(i).isValid()}
    ids = [field.feature.id()]
    layer.beginEditCommand("AgroGrid — podział pola")
    try:
        require(layer.changeGeometry(field.feature.id(), compatible(pieces[0], layer)),
                "Warstwa odrzuciła zmianę geometrii.")
        for geometry in pieces[1:]:
            feature = QgsVectorLayerUtils.createFeature(layer, compatible(geometry, layer), attributes)
            require(layer.addFeature(feature), "Warstwa odrzuciła nową strefę.")
            ids.append(feature.id())
            for index in range(len(layer.fields())):
                valid, errors = QgsVectorLayerUtils.validateAttribute(
                    layer, feature, index, QgsFieldConstraints.ConstraintStrengthHard)
                require(valid, "Niepoprawny atrybut " + layer.fields()[index].name() + ": " + "; ".join(errors))
        layer.endEditCommand()
    except Exception:
        layer.destroyEditCommand()
        raise
    layer.selectByIds(ids)
    layer.triggerRepaint()
    return ids


def export_split(field, pieces, filename):
    field.check_current()
    require(field.layer.isEditable(), "Włącz tryb edycji wybranej warstwy.")
    require(not os.path.exists(filename), "Wybierz nową nazwę pliku GeoPackage.")
    temporary = filename + ".agrogrid-tmp.gpkg"
    require(not os.path.exists(temporary), "Plik roboczy już istnieje. Wybierz inną nazwę.")
    source = field.layer
    result = QgsVectorLayer("MultiPolygon", "AgroGrid — strefy", "memory")
    result.setCrs(source.crs())
    provider = result.dataProvider()
    provider.addAttributes(source.fields())
    result.updateFields()
    pk = set(source.primaryKeyAttributes())
    for index, field_definition in enumerate(result.fields()):
        if field_definition.name().lower() == "fid":
            pk.add(index)
    features = []
    for number, geometry in enumerate(pieces, 1):
        feature = QgsFeature(result.fields())
        attrs = list(field.feature.attributes())
        for index in pk:
            attrs[index] = number
        feature.setAttributes(attrs)
        multi = QgsGeometry(geometry)
        multi.convertToMultiType()
        feature.setGeometry(multi)
        features.append(feature)
    require(provider.addFeatures(features)[0], "Nie można utworzyć nowej warstwy.")
    result.updateExtents()
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "GPKG"
    options.layerName = "strefy"
    try:
        error = QgsVectorFileWriter.writeAsVectorFormatV3(
            result, temporary, QgsProject.instance().transformContext(), options)
        require(error[0] == QgsVectorFileWriter.NoError, "Błąd zapisu GeoPackage: " + str(error[1]))
        verify_export(temporary, features)
        # Windows rename fails if the destination appeared meanwhile, preserving that file.
        os.rename(temporary, filename)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
    layer = QgsVectorLayer(filename + "|layername=strefy", os.path.splitext(os.path.basename(filename))[0], "ogr")
    require(layer.isValid(), "Nie udało się otworzyć zapisanej warstwy.")
    if source.renderer():
        layer.setRenderer(source.renderer().clone())
    return layer


def verify_export(filename, expected):
    # OGR opens an independent handle. QGIS's pooled OGR connections would keep
    # the file locked on Windows during the final rename.
    dataset = ogr.Open(filename, 0)
    require(dataset is not None, "Nie udało się odczytać zapisanego pliku.")
    saved_layer = dataset.GetLayerByName("strefy")
    try:
        require(saved_layer is not None and saved_layer.GetFeatureCount() == len(expected),
                "Zapisany plik jest niekompletny.")
        for expected_feature in expected:
            feature = saved_layer.GetNextFeature()
            geometry = QgsGeometry()
            require(feature is not None and feature.GetGeometryRef() is not None,
                    "Brak geometrii w zapisanej strefie.")
            geometry.fromWkb(bytes(feature.GetGeometryRef().ExportToWkb()))
            require(geometry.isTopologicallyEqual(expected_feature.geometry()),
                    "Zapisany plik ma inną geometrię.")
            feature = None
    finally:
        saved_layer = None
        dataset = None
