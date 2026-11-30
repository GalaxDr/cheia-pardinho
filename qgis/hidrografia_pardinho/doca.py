# -*- coding: utf-8 -*-
import os
import numpy as np
from qgis.PyQt.QtCore import Qt, QTimer, QPointF
from qgis.PyQt.QtGui import QColor, QPainter, QPen, QPolygonF, QFont
from qgis.PyQt.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QLabel, QPushButton, QSlider,
                                 QComboBox, QSpinBox, QCheckBox, QScrollArea, QApplication, QSizePolicy, QGridLayout)
from qgis.core import (QgsProject, QgsRasterLayer, QgsVectorLayer, QgsFeature, QgsGeometry, QgsPointXY, QgsCoordinateReferenceSystem,
                       QgsCoordinateTransform, QgsColorRampShader, QgsRasterShader, QgsSingleBandPseudoColorRenderer, QgsFillSymbol,
                       QgsLineSymbol, QgsMarkerSymbol, QgsLayerTreeGroup, QgsRectangle)
from qgis.gui import QgsMapToolEmitPoint
from . import nucleo as N

GRUPO = "Hidrografia Pardinho"
NOMES = {"regioes_homogeneas": "Regiões homogêneas", "contorno_bacia": "Contorno da sub-bacia", "drenagem": "Rios e arroios",
         "trechos_revitalizar": "Trechos a revitalizar", "pontos_coleta": "Pontos de coleta", "estacoes_defesa_civil": "Estações da Defesa Civil", "foz": "Foz"}
CRS = QgsCoordinateReferenceSystem("EPSG:31982")


def fmt(v, d=1):
    return f"{v:,.{d}f}".replace(",", "X").replace(".", ",").replace("X", ".")


class Hidrograma(QWidget):
    """Grafico simples da vazao na foz e no ponto escolhido (sem dependencias)."""
    def __init__(self):
        super().__init__(); self.setMinimumHeight(150); self.series = []
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def definir(self, series):
        self.series = series; self.update()

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height(); L, R, T, B = 40, w - 8, 8, h - 22
        p.fillRect(self.rect(), self.palette().base())
        ymax = max([float(np.max(s[0])) for s in self.series if len(s[0])] + [1.0]) * 1.1
        tmax = 26.0
        p.setPen(QPen(QColor(150, 150, 150), 1)); f = QFont(); f.setPointSize(7); p.setFont(f)
        p.drawLine(L, B, R, B); p.drawLine(L, T, L, B)
        for t in (0, 6, 12, 18, 24):
            x = L + (R - L) * t / tmax; p.drawText(int(x) - 8, B + 14, f"{t} h")
        for k in range(0, 5):
            v = ymax * k / 4; y = B - (B - T) * k / 4; p.drawText(2, int(y) + 4, fmt(v, 0))
        for Q, cor, rot in self.series:
            pts = QPolygonF([QPointF(L + (R - L) * (i / 10) / tmax, B - (B - T) * q / ymax) for i, q in enumerate(Q[:int(tmax * 10)])])
            p.setPen(QPen(QColor(cor), 2)); p.drawPolyline(pts)
        y = T + 2
        for Q, cor, rot in self.series:
            p.setPen(QPen(QColor(cor), 2)); p.drawLine(R - 120, y + 5, R - 106, y + 5); p.setPen(QColor(90, 90, 90)); p.drawText(R - 102, y + 9, rot); y += 13
        p.setPen(QColor(90, 90, 90)); p.drawText(L + 4, T + 10, "m³/s")
        p.end()


class Doca(QDockWidget):
    def __init__(self, iface):
        super().__init__("Hidrografia Pardinho")
        self.iface = iface; self.canvas = iface.mapCanvas()
        self.setObjectName("HidrografiaPardinhoDock")
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.b = N.Bacia()
        finally:
            QApplication.restoreOverrideCursor()
        self.sel = None; self.ponto = None; self.vivo = None; self.q = None
        self.cam_cheia = None; self.cam_vivo = None; self.cam_esc = None
        self.lyr_area = self.lyr_caminho = self.lyr_ponto = None
        self.ferramenta = QgsMapToolEmitPoint(self.canvas)
        self.ferramenta.canvasClicked.connect(self.clique)
        self._montar()
        self.timer = QTimer(self); self.timer.setSingleShot(True); self.timer.timeout.connect(self.atualizar_cheia)
        self.recalcular()

    # ---------------------------------------------------------------- interface
    def _montar(self):
        sc = QScrollArea(); sc.setWidgetResizable(True); w = QWidget(); v = QVBoxLayout(w); sc.setWidget(w); self.setWidget(sc)

        g = QGroupBox("Seguir a água"); l = QVBoxLayout(g)
        l.addWidget(self._hint("Clique perto de um arroio ou rio. O ponto se encaixa no curso d'água mais próximo; aparece a área que escoa para ele e o caminho da água até a foz."))
        h = QHBoxLayout(); self.bt_ponto = QPushButton("Escolher ponto no mapa"); self.bt_ponto.setCheckable(True)
        self.bt_ponto.toggled.connect(self.ativar_ferramenta); h.addWidget(self.bt_ponto)
        bl = QPushButton("Limpar"); bl.clicked.connect(self.limpar); h.addWidget(bl); l.addLayout(h)
        self.lb_ponto = QLabel("Nenhum ponto escolhido."); self.lb_ponto.setWordWrap(True); l.addWidget(self.lb_ponto)
        v.addWidget(g)

        g = QGroupBox("Nível de cheia"); l = QVBoxLayout(g)
        h = QHBoxLayout(); h.addWidget(QLabel("Medido a partir de"))
        self.cb_ref = QComboBox(); self.cb_ref.addItem("Rios principais (≥ 50 km²)", "rios"); self.cb_ref.addItem("Todos os arroios (≥ 1 km²)", "arroios")
        self.cb_ref.currentIndexChanged.connect(lambda: self.timer.start(150)); h.addWidget(self.cb_ref); l.addLayout(h)
        h = QHBoxLayout(); self.sl = QSlider(Qt.Horizontal); self.sl.setRange(0, 200); self.sl.setValue(0)
        self.sl.valueChanged.connect(self._mudou_nivel); h.addWidget(self.sl); self.lb_nivel = QLabel("0,0 m"); self.lb_nivel.setMinimumWidth(48); h.addWidget(self.lb_nivel); l.addLayout(h)
        self.lb_cheia = QLabel("Arraste para subir o nível do rio."); self.lb_cheia.setWordWrap(True); l.addWidget(self.lb_cheia)
        self.bt_vivo = QPushButton("Usar o nível atual da Defesa Civil"); self.bt_vivo.clicked.connect(self.nivel_vivo); l.addWidget(self.bt_vivo)
        self.lb_vivo = QLabel(""); self.lb_vivo.setWordWrap(True); l.addWidget(self.lb_vivo)
        v.addWidget(g)

        g = QGroupBox("Chuva e escoamento"); l = QGridLayout(g)
        l.addWidget(QLabel("Chuva em 1 hora (mm)"), 0, 0); self.sp_chuva = QSpinBox(); self.sp_chuva.setRange(5, 250); self.sp_chuva.setValue(60); l.addWidget(self.sp_chuva, 0, 1)
        l.addWidget(QLabel("Solo antes da chuva"), 1, 0); self.cb_umid = QComboBox(); [self.cb_umid.addItem(t, k) for t, k in (("Seco", 1), ("Normal", 2), ("Encharcado", 3))]
        self.cb_umid.setCurrentIndex(1); l.addWidget(self.cb_umid, 1, 1)
        self.ck_cons = QCheckBox("Práticas conservacionistas nas lavouras e no mosaico"); self.ck_mata = QCheckBox("Mata ciliar de 30 m nos arroios e rios"); self.ck_pasto = QCheckBox("Pastagens bem manejadas")
        for k, c in enumerate((self.ck_cons, self.ck_mata, self.ck_pasto)): l.addWidget(c, 2 + k, 0, 1, 2)
        self.ck_mapa = QCheckBox("Mostrar no mapa quanto cada lugar escoa"); l.addWidget(self.ck_mapa, 5, 0, 1, 2)
        for wdg in (self.sp_chuva,): wdg.valueChanged.connect(self.recalcular)
        self.cb_umid.currentIndexChanged.connect(self.recalcular)
        for c in (self.ck_cons, self.ck_mata, self.ck_pasto, self.ck_mapa): c.toggled.connect(self.recalcular)
        self.lb_foz = QLabel(""); self.lb_foz.setWordWrap(True); l.addWidget(self.lb_foz, 6, 0, 1, 2)
        self.graf = Hidrograma(); l.addWidget(self.graf, 7, 0, 1, 2)
        self.lb_reg = QLabel(""); self.lb_reg.setWordWrap(True); l.addWidget(self.lb_reg, 8, 0, 1, 2)
        v.addWidget(g)

        g = QGroupBox("Camadas"); l = QVBoxLayout(g)
        bb = QPushButton("Carregar drenagem, contorno, regiões e pontos"); bb.clicked.connect(self.carregar_base); l.addWidget(bb)
        l.addWidget(self._hint("Sistema de referência dos dados: SIRGAS 2000 / UTM 22S (EPSG:31982), grade de 30 m. Os valores servem para comparar lugares e cenários; para vazões absolutas é preciso calibrar com medições."))
        v.addWidget(g); v.addStretch(1)

    def _hint(self, t):
        lb = QLabel(t); lb.setWordWrap(True); lb.setStyleSheet("color: #666;"); return lb

    # ---------------------------------------------------------------- camadas
    def _grupo(self):
        root = QgsProject.instance().layerTreeRoot(); g = root.findGroup(GRUPO)
        return g or root.insertGroup(0, GRUPO)

    def _add(self, lyr, pos="topo"):
        """pos: "topo" (resultados vetoriais), "base" (camadas de referencia), "cheia" (abaixo dos vetores) ou "fundo"."""
        QgsProject.instance().addMapLayer(lyr, False)
        g = self._grupo()
        if pos == "topo": g.insertLayer(0, lyr)
        elif pos == "cheia":
            filhos = [c for c in g.children() if hasattr(c, "layer") and c.layer() is not None]
            k = sum(1 for c in filhos if c.layer().type() == c.layer().VectorLayer)
            g.insertLayer(k, lyr)
        else: g.addLayer(lyr)
        return lyr

    def _remover(self, lyr):
        try:
            if lyr is not None and QgsProject.instance().mapLayer(lyr.id()): QgsProject.instance().removeMapLayer(lyr.id())
        except RuntimeError:
            pass

    def carregar_base(self):
        gp = os.path.join(N.PASTA, "camadas_base.gpkg")
        for nome in ["regioes_homogeneas", "contorno_bacia", "drenagem", "trechos_revitalizar", "pontos_coleta", "foz"][::-1]:
            lyr = QgsVectorLayer(f"{gp}|layername={nome}", NOMES[nome], "ogr")
            if lyr.isValid(): self._add(lyr, "cheia")
        self._zoom_bacia()

    def _zoom_bacia(self):
        g = self.b.gt; ext = QgsRectangle(g[0], g[3] + g[5] * self.b.H, g[0] + g[1] * self.b.W, g[3])
        try:
            tr = QgsCoordinateTransform(CRS, self.canvas.mapSettings().destinationCrs(), QgsProject.instance())
            self.canvas.setExtent(tr.transformBoundingBox(ext)); self.canvas.refresh()
        except Exception:
            pass

    # ---------------------------------------------------------------- seguir a agua
    def ativar_ferramenta(self, on):
        if on: self.canvas.setMapTool(self.ferramenta)
        else: self.canvas.unsetMapTool(self.ferramenta)

    def clique(self, pt, botao=None):
        tr = QgsCoordinateTransform(self.canvas.mapSettings().destinationCrs(), CRS, QgsProject.instance())
        p = tr.transform(pt); self.escolher(p.x(), p.y())

    def escolher(self, x, y):
        i = self.b.encaixar(x, y)
        if i is None:
            self.lb_ponto.setText("Fora da sub-bacia. Clique dentro do contorno."); return
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self.ponto = i; self.sel = self.b.montante(i); pts = self.b.jusante(i)
            self._desenhar_area(); self._desenhar_caminho(pts)
            area = self.sel.sum() * N.PX_KM2
            m = self.sel.reshape(self.b.H, self.b.W)
            usos = np.bincount(self.b.uso[m], minlength=9)[1:]; usos = usos / max(usos.sum(), 1) * 100
            top = sorted([(usos[k], N.USO_NOMES[k + 1]) for k in range(8)], reverse=True)[:3]
            chega = self.b.chega.ravel()[i]
            self._txt_ponto = (f"<b>Área que escoa para cá:</b> {fmt(area, 2 if area < 10 else 0)} km² ({fmt(area / self.b.area_bacia * 100, 1)}% da sub-bacia)<br>"
                               f"<b>Até a foz:</b> {fmt(self.b.comprimento_m(pts) / 1000, 1)} km, " +
                               (f"{fmt(self.b.tt.ravel()[i] / 10, 1)} h" if chega else "a água sai do contorno oficial da sub-bacia") +
                               "<br><b>Uso da área:</b> " + ", ".join(f"{n} {fmt(p, 0)}%" for p, n in top))
            self.recalcular()
        finally:
            QApplication.restoreOverrideCursor()

    def _desenhar_area(self):
        from osgeo import gdal, ogr, osr
        self._remover(self.lyr_area)
        m = self.sel.reshape(self.b.H, self.b.W).astype(np.uint8)
        ds = gdal.GetDriverByName("MEM").Create("", self.b.W, self.b.H, 1, gdal.GDT_Byte); ds.SetGeoTransform(self.b.gt)
        s = osr.SpatialReference(); s.ImportFromEPSG(31982); ds.SetProjection(s.ExportToWkt()); ds.GetRasterBand(1).WriteArray(m)
        vds = ogr.GetDriverByName("Memory").CreateDataSource("m"); vl = vds.CreateLayer("a", s, ogr.wkbPolygon)
        vl.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
        gdal.Polygonize(ds.GetRasterBand(1), ds.GetRasterBand(1), vl, 0)
        geoms = [QgsGeometry.fromWkt(f.GetGeometryRef().ExportToWkt()) for f in vl]
        geom = QgsGeometry.unaryUnion(geoms) if geoms else QgsGeometry()
        lyr = QgsVectorLayer("Polygon?crs=EPSG:31982&field=area_km2:double", "Área que escoa para o ponto", "memory")
        f = QgsFeature(lyr.fields()); f.setGeometry(geom); f["area_km2"] = float(self.sel.sum() * N.PX_KM2)
        lyr.dataProvider().addFeature(f); lyr.updateExtents()
        lyr.renderer().setSymbol(QgsFillSymbol.createSimple({"color": "255,214,0,90", "outline_color": "200,150,0,255", "outline_width": "0.5"}))
        self.lyr_area = self._add(lyr)

    def _desenhar_caminho(self, pts):
        self._remover(self.lyr_caminho); self._remover(self.lyr_ponto)
        lyr = QgsVectorLayer("LineString?crs=EPSG:31982&field=km:double", "Caminho da água até a foz", "memory")
        f = QgsFeature(lyr.fields()); f.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(*self.b.centro(k)) for k in pts])); f["km"] = self.b.comprimento_m(pts) / 1000
        lyr.dataProvider().addFeature(f); lyr.updateExtents()
        lyr.renderer().setSymbol(QgsLineSymbol.createSimple({"color": "230,60,40,255", "width": "0.8"}))
        self.lyr_caminho = self._add(lyr)
        lp = QgsVectorLayer("Point?crs=EPSG:31982", "Ponto escolhido", "memory")
        f = QgsFeature(); f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*self.b.centro(pts[0])))); lp.dataProvider().addFeature(f); lp.updateExtents()
        lp.renderer().setSymbol(QgsMarkerSymbol.createSimple({"name": "circle", "color": "255,214,0,255", "outline_color": "40,40,40,255", "size": "3.2"}))
        self.lyr_ponto = self._add(lp)

    def limpar(self):
        for l in (self.lyr_area, self.lyr_caminho, self.lyr_ponto): self._remover(l)
        self.lyr_area = self.lyr_caminho = self.lyr_ponto = None; self.sel = None; self.ponto = None
        self.lb_ponto.setText("Nenhum ponto escolhido."); self.recalcular()

    # ---------------------------------------------------------------- cheia
    def _mudou_nivel(self, v):
        self.vivo = None; self.lb_vivo.setText("")
        self.lb_nivel.setText(f"{fmt(v / 10, 1)} m"); self.timer.start(120)

    def _ref(self):
        return self.cb_ref.currentData()

    def atualizar_cheia(self):
        ref = self._ref()
        if self.vivo is not None:
            return self._mostrar_vivo()
        self._remover(self.cam_vivo); self.cam_vivo = None
        nivel = self.sl.value() / 10
        if nivel <= 0:
            self._remover(self.cam_cheia); self.cam_cheia = None
            self.lb_cheia.setText("Arraste para subir o nível do rio."); self.canvas.refresh(); return
        fonte = os.path.join(N.PASTA, f"hand_{ref}.tif")
        if self.cam_cheia is None or not QgsProject.instance().mapLayer(self.cam_cheia.id()) or self.cam_cheia.source() != fonte:
            self._remover(self.cam_cheia)
            self.cam_cheia = self._add(QgsRasterLayer(fonte, "Cheia (altura acima do rio)"), "cheia")
        # mostra so o que fica abaixo do nivel: cor pela profundidade
        sh = QgsColorRampShader(0, nivel); sh.setColorRampType(QgsColorRampShader.Interpolated); sh.setClip(True)
        sh.setColorRampItemList([QgsColorRampShader.ColorRampItem(0, QColor(11, 47, 128), "≥ " + fmt(nivel, 1) + " m de água"),
                                 QgsColorRampShader.ColorRampItem(nivel * 0.5, QColor(63, 143, 232), ""),
                                 QgsColorRampShader.ColorRampItem(nivel, QColor(198, 230, 255), "raso")])
        rs = QgsRasterShader(); rs.setRasterShaderFunction(sh)
        r = QgsSingleBandPseudoColorRenderer(self.cam_cheia.dataProvider(), 1, rs); r.setOpacity(0.85)
        self.cam_cheia.setRenderer(r); self.cam_cheia.triggerRepaint(); self.iface.layerTreeView().refreshLayerSymbology(self.cam_cheia.id()) if hasattr(self.iface, "layerTreeView") and self.iface.layerTreeView() else None
        a = self.b.area_cheia(nivel, ref)
        self.lb_cheia.setText(f"<b>{fmt(a, 1)} km²</b> alagados fora do leito ({fmt(a / self.b.area_bacia * 100, 1)}% da sub-bacia). "
                              "O terreno tem precisão vertical de alguns metros: abaixo de 1 a 2 m o resultado é indicativo.")

    def nivel_vivo(self):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            est = N.estacoes_defesa_civil()
        except Exception as e:
            QApplication.restoreOverrideCursor()
            self.lb_vivo.setText(f"Não consegui consultar a Defesa Civil: {e}"); return
        QApplication.restoreOverrideCursor()
        if not est:
            self.lb_vivo.setText("As estações de Sinimbu e Santa Cruz do Sul não informaram nível do rio agora."); return
        tr = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), CRS, QgsProject.instance())
        pares = []
        for e in est:
            p = tr.transform(QgsPointXY(e["lon"], e["lat"])); rc = self.b.celula(p.x(), p.y())
            t = self.b.tt_perto(rc[0] * self.b.W + rc[1]) if rc else None
            if t is not None: pares.append((t, e["subida"])); e["tt"] = t
        self.vivo = (est, pares)
        self._remover(getattr(self, "lyr_est", None))
        le = QgsVectorLayer("Point?crs=EPSG:4326&field=estacao:string&field=nivel_m:double&field=acima_normal_m:double&field=leitura:string", "Estações da Defesa Civil (agora)", "memory")
        for e in est:
            f = QgsFeature(le.fields()); f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(e["lon"], e["lat"])))
            f["estacao"] = f"{e['cidade']} · {fmt(e['nivel'], 2)} m"; f["nivel_m"] = e["nivel"]; f["acima_normal_m"] = e["subida"]; f["leitura"] = str(e.get("hora") or "")
            le.dataProvider().addFeature(f)
        le.updateExtents()
        le.renderer().setSymbol(QgsMarkerSymbol.createSimple({"name": "square", "color": "105,168,47,255", "outline_color": "30,30,30,255", "size": "3.6"}))
        from qgis.core import QgsPalLayerSettings, QgsVectorLayerSimpleLabeling, QgsTextFormat, QgsTextBufferSettings
        pls = QgsPalLayerSettings(); pls.fieldName = "estacao"; pls.enabled = True
        tf = QgsTextFormat(); tf.setSize(9); bf = QgsTextBufferSettings(); bf.setEnabled(True); bf.setSize(1); bf.setColor(QColor("white")); tf.setBuffer(bf); pls.setFormat(tf)
        le.setLabeling(QgsVectorLayerSimpleLabeling(pls)); le.setLabelsEnabled(True)
        self.lyr_est = self._add(le)
        self.cb_ref.blockSignals(True); self.cb_ref.setCurrentIndex(0); self.cb_ref.blockSignals(False)
        self._mostrar_vivo()

    def _mostrar_vivo(self):
        est, pares = self.vivo
        self._remover(self.cam_cheia); self.cam_cheia = None; self._remover(self.cam_vivo); self.cam_vivo = None
        txt = " · ".join(f"<b>{e['cidade']}</b>: {fmt(e['nivel'], 2)} m na régua, {fmt(e['subida'], 2)} m acima do normal ({fmt(e['normal'], 2)} m)" for e in est)
        if pares and max(p[1] for p in pares) > 0:
            nivel = self.b.nivel_interpolado(pares); prof = self.b.profundidade(nivel, "rios")
            fonte = self.b.salvar_tif(prof, "cheia_vivo")
            lyr = QgsRasterLayer(fonte, "Cheia com o nível atual (Defesa Civil)")
            mx = max(float(np.nanmax(prof)) if np.isfinite(prof).any() else 0.1, 0.1)
            sh = QgsColorRampShader(0, mx); sh.setColorRampType(QgsColorRampShader.Interpolated)
            sh.setColorRampItemList([QgsColorRampShader.ColorRampItem(0, QColor(198, 230, 255), "raso"), QgsColorRampShader.ColorRampItem(mx, QColor(11, 47, 128), f"{fmt(mx, 1)} m")])
            rs = QgsRasterShader(); rs.setRasterShaderFunction(sh); r = QgsSingleBandPseudoColorRenderer(lyr.dataProvider(), 1, rs); r.setOpacity(0.85); lyr.setRenderer(r)
            self.cam_vivo = self._add(lyr, "cheia")
            leito = self.b.canal == 2; a = (np.isfinite(prof) & ~leito).sum() * N.PX_KM2
            txt += f"<br><b>{fmt(a, 1)} km²</b> alagados fora do leito. Entre as estações o nível é interpolado ao longo do rio; o normal é o menor nível dos últimos 30 dias."
        else:
            txt += "<br>O rio está no nível normal: nada alagado fora do leito."
        self.lb_vivo.setText(txt); self.lb_cheia.setText("Mostrando o nível atual. Mexa no controle para voltar ao modo manual.")
        self.canvas.refresh()

    # ---------------------------------------------------------------- chuva
    def recalcular(self, *a):
        P = self.sp_chuva.value(); um = self.cb_umid.currentData()
        cen = dict(conserv=self.ck_cons.isChecked(), mata=self.ck_mata.isChecked(), pasto=self.ck_pasto.isChecked())
        tem_cen = any(cen.values())
        q = self.b.escoamento(P, um, **cen); self.q = q
        Q, _ = self.b.hidrograma(q)
        series = [(Q, "#1f5fbf", "foz")]
        txt = (f"<b>Na foz:</b> pico de {fmt(Q.max(), 0)} m³/s cerca de {fmt(np.argmax(Q) / 10, 1)} h depois da chuva; "
               f"{fmt(q[self.b.mask].mean() / P * 100, 0)}% da chuva vira enxurrada ({fmt(q[self.b.mask].sum() * 0.9 / 1e6, 1)} milhões de m³).")
        if tem_cen:
            Qb, _ = self.b.hidrograma(self.b.escoamento(P, um)); series.append((Qb, "#9e9e9e", "manejo atual"))
            txt += f" Em relação ao manejo atual: <b>{'−' if Q.max() <= Qb.max() else '+'}{fmt(abs(Q.max() / Qb.max() - 1) * 100, 0)}%</b> no pico."
        if self.sel is not None:
            Qp, _ = self.b.hidrograma(q, self.sel, self.ponto); series.append((Qp, "#e6a800", "ponto escolhido"))
            tp = int(np.argmax(Q)); m = self.sel.reshape(self.b.H, self.b.W) & self.b.chega
            jan_t = self.b.tt; jan = self.b.chega & (jan_t > tp - 10) & (jan_t <= tp)
            vt = (q[jan] * 0.9).sum(); vp = (q[jan & m] * 0.9).sum()
            self.lb_ponto.setText(self._txt_ponto + f"<br><b>No ponto:</b> pico de {fmt(Qp.max(), 0 if Qp.max() >= 10 else 2)} m³/s; esta área responde por "
                                  f"{fmt(vp / vt * 100 if vt else 0, 1)}% do pico na foz.")
        self.lb_foz.setText(txt); self.graf.definir(series)
        regs, _ = self.b.contrib_regioes(q, Q)
        self.lb_reg.setText("<b>Regiões que mais contribuem para o pico na foz:</b> " + ", ".join(f"R{r:02d} {fmt(p, 0)}%" for r, p in regs[:5]))
        self._remover(self.cam_esc); self.cam_esc = None
        if self.ck_mapa.isChecked():
            fonte = self.b.salvar_tif(np.where(self.b.mask, q, np.nan), "escoamento")
            lyr = QgsRasterLayer(fonte, f"Enxurrada com {P} mm (mm)")
            sh = QgsColorRampShader(0, P * 0.8); sh.setColorRampType(QgsColorRampShader.Interpolated)
            sh.setColorRampItemList([QgsColorRampShader.ColorRampItem(0, QColor(255, 255, 204), "0 mm"), QgsColorRampShader.ColorRampItem(P * 0.4, QColor(65, 182, 196), ""),
                                     QgsColorRampShader.ColorRampItem(P * 0.8, QColor(37, 52, 148), f"{fmt(P * 0.8, 0)} mm")])
            rs = QgsRasterShader(); rs.setRasterShaderFunction(sh); r = QgsSingleBandPseudoColorRenderer(lyr.dataProvider(), 1, rs); r.setOpacity(0.75); lyr.setRenderer(r)
            self.cam_esc = self._add(lyr, "fundo")

    def closeEvent(self, ev):
        self.bt_ponto.setChecked(False); super().closeEvent(ev)
