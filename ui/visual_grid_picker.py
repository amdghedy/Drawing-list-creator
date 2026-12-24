import io
import os
import re
from typing import Any, Dict, List, Optional, Tuple

import ezdxf
from ezdxf.addons.drawing import Frontend, RenderContext
from ezdxf.addons.drawing.pyqt import PyQtBackend
import pdfplumber
import pypdfium2 as pdfium
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from extractors.cad_extractor import CADExtractor
from extractors.dwg_reader import load_cad_document
from extractors.pdf_extractor import format_assembled_drawing_number


class DrawingGraphicsView(QGraphicsView):
    box_changed = Signal(float, float, float, float)

    def __init__(self, scene: QGraphicsScene, parent=None):
        super().__init__(scene, parent)
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setViewportUpdateMode(QGraphicsView.FullViewportUpdate)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)

        self.zoom_factor = 1.0
        self.is_panning = False
        self.is_selecting = False
        self.pan_start_pos = None
        self.select_start_pos = None

        self.x_min_pct = 70.0
        self.y_min_pct = 80.0
        self.x_max_pct = 100.0
        self.y_max_pct = 100.0

        self.doc_width = 1000.0
        self.doc_height = 700.0
        self.pixmap_item: Optional[QGraphicsPixmapItem] = None
        self.rect_item: Optional[QGraphicsRectItem] = None
        self._init_scene()

    def _init_scene(self) -> None:
        self.scene().clear()
        self.scene().setSceneRect(0, 0, self.doc_width, self.doc_height)

        bg = QPixmap(int(self.doc_width), int(self.doc_height))
        bg.fill(QColor("#FFFFFF"))
        painter = QPainter(bg)
        painter.setPen(QPen(QColor("#E0E0E0"), 1, Qt.DashLine))
        for i in range(1, 10):
            x = self.doc_width * (i / 10.0)
            painter.drawLine(int(x), 0, int(x), int(self.doc_height))
            y = self.doc_height * (i / 10.0)
            painter.drawLine(0, int(y), int(self.doc_width), int(y))
        painter.end()

        self.pixmap_item = self.scene().addPixmap(bg)
        pen = QPen(QColor("#0078D7"), 2, Qt.SolidLine)
        brush = QBrush(QColor(0, 120, 215, 70))
        self.rect_item = self.scene().addRect(0, 0, 100, 100, pen, brush)
        self.rect_item.setZValue(10)
        self.update_box_graphics()

    def set_document_image(self, pixmap: QPixmap) -> None:
        self.scene().clear()
        self.doc_width = float(pixmap.width())
        self.doc_height = float(pixmap.height())
        self.scene().setSceneRect(0, 0, self.doc_width, self.doc_height)
        self.pixmap_item = self.scene().addPixmap(pixmap)
        self.pixmap_item.setZValue(0)

        pen = QPen(QColor("#0078D7"), 3, Qt.SolidLine)
        brush = QBrush(QColor(0, 120, 215, 70))
        self.rect_item = self.scene().addRect(0, 0, 100, 100, pen, brush)
        self.rect_item.setZValue(10)
        self.update_box_graphics()
        self.fitInView(self.scene().sceneRect(), Qt.KeepAspectRatio)

    def _resolve_cad_layout(self, doc: ezdxf.document.Drawing, space: str = "model"):
        if space == "model":
            return doc.modelspace()
        if space.startswith("layout:"):
            lname = space.split(":", 1)[1]
            if lname in doc.layouts:
                return doc.layouts.get(lname)
        if space == "paper":
            for layout in doc.layouts:
                if layout.is_active_paperspace:
                    return layout
            for layout in doc.layouts:
                if not layout.is_modelspace:
                    return layout
        return doc.modelspace()

    def render_cad_document(self, doc: ezdxf.document.Drawing, space: str = "model") -> None:
        self.scene().clear()
        target_layout = self._resolve_cad_layout(doc, space)
        try:
            ctx = RenderContext(doc)
            backend = PyQtBackend(self.scene())
            Frontend(ctx, backend).draw_layout(target_layout, finalize=True)
            rect = self.scene().itemsBoundingRect()
            if rect.isEmpty() or rect.width() <= 0 or rect.height() <= 0:
                self._render_cad_fallback(target_layout)
                rect = self.scene().itemsBoundingRect()
            if rect.isEmpty() or rect.width() <= 0 or rect.height() <= 0:
                rect = QRectF(0, 0, 1000.0, 700.0)
            self.doc_width = float(rect.width())
            self.doc_height = float(rect.height())
            self.scene().setSceneRect(rect)

            pen = QPen(QColor("#0078D7"), max(rect.width(), rect.height()) * 0.003, Qt.SolidLine)
            brush = QBrush(QColor(0, 120, 215, 70))
            self.rect_item = self.scene().addRect(0, 0, 100, 100, pen, brush)
            self.rect_item.setZValue(10)
            self.update_box_graphics()
            self.fitInView(self.scene().sceneRect(), Qt.KeepAspectRatio)
        except Exception as exc:
            print(f"CAD rendering error: {exc}")
            try:
                self.scene().clear()
                self._render_cad_fallback(target_layout)
                rect = self.scene().itemsBoundingRect()
                if not rect.isEmpty() and rect.width() > 0 and rect.height() > 0:
                    self.doc_width = float(rect.width())
                    self.doc_height = float(rect.height())
                    self.scene().setSceneRect(rect)
                    pen = QPen(QColor("#0078D7"), max(rect.width(), rect.height()) * 0.003, Qt.SolidLine)
                    brush = QBrush(QColor(0, 120, 215, 70))
                    self.rect_item = self.scene().addRect(0, 0, 100, 100, pen, brush)
                    self.rect_item.setZValue(10)
                    self.update_box_graphics()
                    self.fitInView(self.scene().sceneRect(), Qt.KeepAspectRatio)
                    return
            except Exception:
                pass
            self._init_scene()

    def _render_cad_fallback(self, msp) -> None:
        """Lightweight fallback vector renderer for complex DXFs."""
        line_pen = QPen(QColor("#D0D0D0"), 0)
        for ent in msp:
            etype = ent.dxftype()
            try:
                if etype == "LINE":
                    s, e = ent.dxf.start, ent.dxf.end
                    self.scene().addLine(float(s[0]), -float(s[1]), float(e[0]), -float(e[1]), line_pen)
                elif etype == "LWPOLYLINE":
                    pts = list(ent.get_points("xy"))
                    for i in range(len(pts) - 1):
                        self.scene().addLine(pts[i][0], -pts[i][1], pts[i + 1][0], -pts[i + 1][1], line_pen)
                    if ent.closed and len(pts) > 2:
                        self.scene().addLine(pts[-1][0], -pts[-1][1], pts[0][0], -pts[0][1], line_pen)
                elif etype == "CIRCLE":
                    c, r = ent.dxf.center, float(ent.dxf.radius)
                    self.scene().addEllipse(float(c[0]) - r, -float(c[1]) - r, 2 * r, 2 * r, line_pen)
            except Exception:
                continue

    def set_range(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self.x_min_pct = max(0.0, min(100.0, x1))
        self.y_min_pct = max(0.0, min(100.0, y1))
        self.x_max_pct = max(0.0, min(100.0, x2))
        self.y_max_pct = max(0.0, min(100.0, y2))
        self.update_box_graphics()

    def update_box_graphics(self) -> None:
        if not self.rect_item:
            return
        sr = self.scene().sceneRect()
        x = sr.left() + (self.x_min_pct / 100.0) * sr.width()
        y = sr.top() + (self.y_min_pct / 100.0) * sr.height()
        w = ((self.x_max_pct - self.x_min_pct) / 100.0) * sr.width()
        h = ((self.y_max_pct - self.y_min_pct) / 100.0) * sr.height()
        self.rect_item.setRect(x, y, max(0.0, w), max(0.0, h))

    def wheelEvent(self, event) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self.scale(factor, factor)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MiddleButton or (
            event.button() == Qt.LeftButton and (event.modifiers() & Qt.ControlModifier)
        ):
            self.is_panning = True
            self.pan_start_pos = event.position().toPoint()
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
            return

        if event.button() == Qt.LeftButton:
            scene_pos = self.mapToScene(event.position().toPoint())
            sr = self.scene().sceneRect()
            self.is_selecting = True
            self.select_start_pos = scene_pos
            px = max(0.0, min(100.0, ((scene_pos.x() - sr.left()) / (sr.width() or 1.0)) * 100.0))
            py = max(0.0, min(100.0, ((scene_pos.y() - sr.top()) / (sr.height() or 1.0)) * 100.0))
            self.x_min_pct = self.x_max_pct = px
            self.y_min_pct = self.y_max_pct = py
            self.update_box_graphics()
            event.accept()
            return

        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self.is_panning and self.pan_start_pos is not None:
            curr = event.position().toPoint()
            delta = curr - self.pan_start_pos
            self.pan_start_pos = curr
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
            self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())
            event.accept()
            return

        if self.is_selecting and self.select_start_pos is not None:
            curr = self.mapToScene(event.position().toPoint())
            sr = self.scene().sceneRect()
            x1 = max(0.0, min(100.0, ((self.select_start_pos.x() - sr.left()) / (sr.width() or 1.0)) * 100.0))
            y1 = max(0.0, min(100.0, ((self.select_start_pos.y() - sr.top()) / (sr.height() or 1.0)) * 100.0))
            x2 = max(0.0, min(100.0, ((curr.x() - sr.left()) / (sr.width() or 1.0)) * 100.0))
            y2 = max(0.0, min(100.0, ((curr.y() - sr.top()) / (sr.height() or 1.0)) * 100.0))
            self.x_min_pct, self.x_max_pct = min(x1, x2), max(x1, x2)
            self.y_min_pct, self.y_max_pct = min(y1, y2), max(y1, y2)
            self.update_box_graphics()
            event.accept()
            return

        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self.is_panning:
            self.is_panning = False
            self.setCursor(Qt.ArrowCursor)
            event.accept()
            return

        if self.is_selecting:
            self.is_selecting = False
            self.box_changed.emit(
                self.x_min_pct, self.y_min_pct, self.x_max_pct, self.y_max_pct
            )
            event.accept()
            return

        super().mouseReleaseEvent(event)


class VisualGridPickerDialog(QDialog):
    def __init__(
        self,
        target_field: str,
        x_min: float,
        y_min: float,
        x_max: float,
        y_max: float,
        delimiter: str = "-",
        exclude_rev: bool = True,
        parent=None,
    ):
        super().__init__(parent)
        self.setWindowTitle(f"Define X-Y Grid Location: {target_field}")
        self.resize(900, 700)

        self.target_field = target_field
        self.sample_pdf_path: Optional[str] = None
        self.sample_cad_path: Optional[str] = None
        self.sample_cad_doc: Optional[ezdxf.document.Drawing] = None
        self.sample_cad_extractor: Optional[CADExtractor] = None

        layout = QVBoxLayout(self)

        # Toolbar
        top_bar = QHBoxLayout()
        btn_attach = QPushButton("📎 Attach Sample Drawing (PDF / CAD / Image)")
        btn_attach.setStyleSheet(
            "background-color: #5C2D91; color: white; font-weight: bold; padding: 6px 12px;"
        )
        btn_attach.clicked.connect(self._on_attach_sample)
        top_bar.addWidget(btn_attach)
        top_bar.addSpacing(10)

        top_bar.addWidget(QLabel("CAD Space:"))
        self.combo_cad_space = QComboBox()
        self.combo_cad_space.addItem("Model Space", "model")
        self.combo_cad_space.addItem("Sheet Space (Paper Space)", "paper")
        self.combo_cad_space.setEnabled(False)
        self.combo_cad_space.currentIndexChanged.connect(self._on_cad_space_changed)
        top_bar.addWidget(self.combo_cad_space)
        top_bar.addSpacing(10)

        btn_zin = QPushButton("🔍 Zoom In (+)")
        btn_zin.clicked.connect(self._zoom_in)
        btn_zout = QPushButton("🔍 Zoom Out (-)")
        btn_zout.clicked.connect(self._zoom_out)
        btn_fit = QPushButton("🔄 Fit View")
        btn_fit.clicked.connect(self._fit_view)
        top_bar.addWidget(btn_zin)
        top_bar.addWidget(btn_zout)
        top_bar.addWidget(btn_fit)
        top_bar.addStretch()

        self.lbl_sample_info = QLabel("No sample loaded (Showing grid)")
        self.lbl_sample_info.setStyleSheet("font-style: italic; color: #666666;")
        top_bar.addWidget(self.lbl_sample_info)
        layout.addLayout(top_bar)

        # Canvas
        self.scene = QGraphicsScene(self)
        self.view = DrawingGraphicsView(self.scene, self)
        self.view.set_range(x_min, y_min, x_max, y_max)
        self.view.box_changed.connect(self._on_view_box_changed)
        layout.addWidget(self.view)

        # Multi-Cell Assembly
        delim_group = QGroupBox("Multi-Cell Title Block Assembly & Delimiter Settings")
        delim_lay = QHBoxLayout(delim_group)
        delim_lay.addWidget(QLabel("Join Delimiter:"))
        self.combo_delim = QComboBox()
        self.combo_delim.addItem("Hyphen (-)", "-")
        self.combo_delim.addItem("Space ( )", " ")
        self.combo_delim.addItem("Underscore (_)", "_")
        self.combo_delim.addItem("Concatenated (None)", "")
        delim_map = {"-": 0, " ": 1, "_": 2, "": 3}
        self.combo_delim.setCurrentIndex(delim_map.get(delimiter, 0))
        self.combo_delim.currentIndexChanged.connect(self._update_text_preview)
        delim_lay.addWidget(self.combo_delim)

        self.chk_exclude_rev = QCheckBox(
            "Exclude Trailing Revision Mark (e.g. strip 'A' from Dwg #)"
        )
        self.chk_exclude_rev.setChecked(exclude_rev)
        self.chk_exclude_rev.stateChanged.connect(self._update_text_preview)
        delim_lay.addWidget(self.chk_exclude_rev)
        delim_lay.addStretch()
        layout.addWidget(delim_group)

        # Live Text Extraction Preview
        prev_group = QGroupBox("Live Text Extraction Preview from Box")
        prev_lay = QVBoxLayout(prev_group)
        self.lbl_preview_text = QLabel("Drag box over drawing sheet to extract text...")
        self.lbl_preview_text.setStyleSheet(
            "font-weight: bold; color: #0078D7; font-size: 11pt;"
        )
        self.lbl_preview_text.setWordWrap(True)
        prev_lay.addWidget(self.lbl_preview_text)
        layout.addWidget(prev_group)

        # Coordinates
        coord_group = QGroupBox("Coordinates (% of Sheet Dimension)")
        coord_lay = QHBoxLayout(coord_group)

        self.spin_xmin = QDoubleSpinBox()
        self.spin_xmin.setRange(0, 100)
        self.spin_xmin.setValue(x_min)
        self.spin_ymin = QDoubleSpinBox()
        self.spin_ymin.setRange(0, 100)
        self.spin_ymin.setValue(y_min)
        self.spin_xmax = QDoubleSpinBox()
        self.spin_xmax.setRange(0, 100)
        self.spin_xmax.setValue(x_max)
        self.spin_ymax = QDoubleSpinBox()
        self.spin_ymax.setRange(0, 100)
        self.spin_ymax.setValue(y_max)

        for lbl, sp in (
            ("X Min %:", self.spin_xmin),
            ("Y Min %:", self.spin_ymin),
            ("X Max %:", self.spin_xmax),
            ("Y Max %:", self.spin_ymax),
        ):
            coord_lay.addWidget(QLabel(lbl))
            coord_lay.addWidget(sp)
            sp.valueChanged.connect(self._on_spin_changed)

        layout.addWidget(coord_group)

        # Buttons
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_apply = QPushButton("Apply Coordinates")
        btn_apply.setStyleSheet(
            "background-color: #0078D7; color: white; font-weight: bold; padding: 6px 16px;"
        )
        btn_apply.clicked.connect(self.accept)
        btn_cancel = QPushButton("Cancel")
        btn_cancel.clicked.connect(self.reject)
        btn_row.addWidget(btn_apply)
        btn_row.addWidget(btn_cancel)
        layout.addLayout(btn_row)

    def _on_attach_sample(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Attach Sample Drawing File",
            "",
            "Supported Drawings (*.pdf *.dxf *.dwg *.png *.jpg *.jpeg);;PDF Files (*.pdf);;CAD Files (*.dxf *.dwg);;Images (*.png *.jpg *.jpeg)",
        )
        if not file_path:
            return

        ext = os.path.splitext(file_path)[1].lower()
        try:
            if ext == ".pdf":
                self.sample_pdf_path = file_path
                self.sample_cad_path = None
                self.sample_cad_doc = None
                self.sample_cad_extractor = None
                self.combo_cad_space.setEnabled(False)

                pdf_doc = pdfium.PdfDocument(file_path)
                page = pdf_doc[0]
                pil_img = page.render(scale=2).to_pil()
                buf = io.BytesIO()
                pil_img.save(buf, format="PNG")
                qimg = QImage.fromData(buf.getvalue())
                self.view.set_document_image(QPixmap.fromImage(qimg))
                self.lbl_sample_info.setText(f"Loaded PDF: {os.path.basename(file_path)}")
                self._update_text_preview()

            elif ext in (".dxf", ".dwg"):
                self.sample_pdf_path = None
                doc, engine, err = load_cad_document(file_path)
                if doc is not None:
                    self.sample_cad_path = file_path
                    self.sample_cad_doc = doc
                    self._populate_cad_spaces(doc)
                    selected_space = self.combo_cad_space.currentData() or "model"
                    self.sample_cad_extractor = CADExtractor(file_path, space=selected_space)
                    self.view.render_cad_document(doc, space=selected_space)
                    self.lbl_sample_info.setText(
                        f"Loaded CAD ({engine}): {os.path.basename(file_path)}"
                    )
                    self._update_text_preview()
                else:
                    self.sample_cad_path = None
                    self.sample_cad_doc = None
                    self.sample_cad_extractor = None
                    self.combo_cad_space.setEnabled(False)
                    QMessageBox.warning(
                        self,
                        "CAD Preview Note",
                        f"CAD file attached, but vector preview could not be rendered ({err}).",
                    )

            elif ext in (".png", ".jpg", ".jpeg", ".bmp"):
                self.sample_pdf_path = None
                self.sample_cad_path = None
                self.sample_cad_doc = None
                self.sample_cad_extractor = None
                self.combo_cad_space.setEnabled(False)
                self.view.set_document_image(QPixmap(file_path))
                self.lbl_sample_info.setText(f"Loaded Image: {os.path.basename(file_path)}")
        except Exception as exc:
            QMessageBox.critical(
                self, "Error Loading Sample", f"Failed to load preview for file: {exc}"
            )

    def _populate_cad_spaces(self, doc: ezdxf.document.Drawing) -> None:
        self.combo_cad_space.blockSignals(True)
        self.combo_cad_space.clear()
        self.combo_cad_space.addItem("Model Space", "model")
        paper_layouts = [l.name for l in doc.layouts if not l.is_modelspace]
        if paper_layouts:
            for lname in paper_layouts:
                self.combo_cad_space.addItem(f"Sheet Space ({lname})", f"layout:{lname}")
        else:
            self.combo_cad_space.addItem("Sheet Space (Paper Space)", "paper")
        self.combo_cad_space.setCurrentIndex(0)
        self.combo_cad_space.setEnabled(True)
        self.combo_cad_space.blockSignals(False)

    def _on_cad_space_changed(self) -> None:
        if not self.sample_cad_doc or not self.sample_cad_path:
            return
        selected_space = self.combo_cad_space.currentData() or "model"
        if self.sample_cad_extractor is not None:
            self.sample_cad_extractor._parse_entities(space=selected_space)
        else:
            self.sample_cad_extractor = CADExtractor(self.sample_cad_path, space=selected_space)
        self.view.render_cad_document(self.sample_cad_doc, space=selected_space)
        self._update_text_preview()

    def _zoom_in(self) -> None:
        self.view.scale(1.25, 1.25)

    def _zoom_out(self) -> None:
        self.view.scale(0.8, 0.8)

    def _fit_view(self) -> None:
        self.view.fitInView(self.scene.sceneRect(), Qt.KeepAspectRatio)

    def _on_view_box_changed(self, x1: float, y1: float, x2: float, y2: float) -> None:
        for sp, val in (
            (self.spin_xmin, x1),
            (self.spin_ymin, y1),
            (self.spin_xmax, x2),
            (self.spin_ymax, y2),
        ):
            sp.blockSignals(True)
            sp.setValue(val)
            sp.blockSignals(False)
        self._update_text_preview()

    def _on_spin_changed(self) -> None:
        self.view.set_range(
            self.spin_xmin.value(),
            self.spin_ymin.value(),
            self.spin_xmax.value(),
            self.spin_ymax.value(),
        )
        self._update_text_preview()

    def _update_text_preview(self) -> None:
        x1 = self.spin_xmin.value()
        x2 = self.spin_xmax.value()
        y1 = self.spin_ymin.value()
        y2 = self.spin_ymax.value()
        delim = self.combo_delim.currentData()
        excl_rev = self.chk_exclude_rev.isChecked()

        if self.sample_pdf_path and os.path.exists(self.sample_pdf_path):
            try:
                with pdfplumber.open(self.sample_pdf_path) as pdf:
                    if not pdf.pages:
                        return
                    page = pdf.pages[0]
                    w, h = float(page.width), float(page.height)
                    bx1, bx2 = (x1 / 100.0) * w, (x2 / 100.0) * w
                    by1, by2 = (y1 / 100.0) * h, (y2 / 100.0) * h
                    words = page.extract_words() or []
                    matched = [
                        wd
                        for wd in words
                        if bx1 <= float(wd.get("x0", 0)) <= bx2
                        and by1 <= float(wd.get("top", 0)) <= by2
                    ]
                    matched.sort(key=lambda wd: (round(float(wd["top"]), 1), float(wd["x0"])))
                    word_texts = [wd["text"] for wd in matched]
                    if word_texts:
                        dwg_no, rev = format_assembled_drawing_number(
                            word_texts, delimiter=delim, exclude_revision=excl_rev
                        )
                        rev_note = f"  (Extracted Rev: '{rev}')" if rev else ""
                        self.lbl_preview_text.setText(f'Extracted: "{dwg_no}"{rev_note}')
                    else:
                        self.lbl_preview_text.setText("No text inside selection box.")
            except Exception as exc:
                self.lbl_preview_text.setText(f"Preview error: {exc}")
            return

        if self.sample_cad_extractor and self.sample_cad_extractor.doc is not None:
            try:
                min_x, min_y, max_x, max_y = self.sample_cad_extractor.bbox
                w = max_x - min_x or 1.0
                h = max_y - min_y or 1.0
                cx1, cx2 = min_x + (x1 / 100.0) * w, min_x + (x2 / 100.0) * w
                cy_top, cy_bot = max_y - (y1 / 100.0) * h, max_y - (y2 / 100.0) * h
                matched = [
                    e
                    for e in self.sample_cad_extractor.extracted_text_entities
                    if cx1 <= e["x"] <= cx2 and cy_bot <= e["y"] <= cy_top
                ]
                matched.sort(key=lambda it: (-round(it["y"], 1), it["x"]))
                word_texts = [it["text"] for it in matched]
                if word_texts:
                    dwg_no, rev = format_assembled_drawing_number(
                        word_texts, delimiter=delim, exclude_revision=excl_rev
                    )
                    rev_note = f"  (Extracted Rev: '{rev}')" if rev else ""
                    self.lbl_preview_text.setText(f'Extracted: "{dwg_no}"{rev_note}')
                else:
                    self.lbl_preview_text.setText("No text inside selection box.")
            except Exception as exc:
                self.lbl_preview_text.setText(f"Preview error: {exc}")
            return

        self.lbl_preview_text.setText(
            f"Box Coordinates: X: {x1:.1f}%-{x2:.1f}%, Y: {y1:.1f}%-{y2:.1f}%"
        )

    def get_values(self) -> Tuple[float, float, float, float, str, bool]:
        return (
            self.spin_xmin.value(),
            self.spin_ymin.value(),
            self.spin_xmax.value(),
            self.spin_ymax.value(),
            self.combo_delim.currentData(),
            self.chk_exclude_rev.isChecked(),
        )
