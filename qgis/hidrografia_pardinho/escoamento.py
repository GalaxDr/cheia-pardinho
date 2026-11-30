# -*- coding: utf-8 -*-
"""Dinamica da direcao de escoamento: gotas animadas sobre o mapa e setas do D8."""
import numpy as np
from qgis.PyQt.QtCore import Qt, QTimer, QLineF, QRectF
from qgis.PyQt.QtGui import QColor, QPen
from qgis.core import (QgsProject, QgsCoordinateTransform, QgsCoordinateReferenceSystem, QgsPointXY, QgsRectangle,
                       QgsVectorLayer, QgsFeature, QgsGeometry, QgsMarkerSymbol, QgsProperty, QgsSymbolLayer)
from qgis.gui import QgsMapCanvasItem

CRS = QgsCoordinateReferenceSystem("EPSG:31982")
ROT = {1: 0, 2: 45, 3: 90, 4: 135, 5: 180, 6: 225, 7: 270, 8: 315}


class _Afim:
    """Converte coordenadas da grade (EPSG:31982) para pixels da tela com uma transformacao afim ajustada
    em 9 pontos da area visivel (rapido para milhares de gotas a cada quadro)."""
    def __init__(self, canvas):
        ms = canvas.mapSettings(); m2p = ms.mapToPixel(); ext = ms.visibleExtent()
        tr = QgsCoordinateTransform(ms.destinationCrs(), CRS, QgsProject.instance())
        src, dst = [], []
        for fx in (0.0, 0.5, 1.0):
            for fy in (0.0, 0.5, 1.0):
                p = QgsPointXY(ext.xMinimum() + fx * ext.width(), ext.yMinimum() + fy * ext.height())
                q = tr.transform(p); px = m2p.transform(p)
                src.append((q.x(), q.y(), 1.0)); dst.append((px.x(), px.y()))
        A = np.array(src); B = np.array(dst)
        self.M = np.linalg.lstsq(A, B, rcond=None)[0]           # 3x2
        # extensao visivel em 31982
        xs, ys = A[:, 0], A[:, 1]
        self.vis = (xs.min(), xs.max(), ys.min(), ys.max())

    def px(self, x, y):
        return x * self.M[0, 0] + y * self.M[1, 0] + self.M[2, 0], x * self.M[0, 1] + y * self.M[1, 1] + self.M[2, 1]


class Gotas(QgsMapCanvasItem):
    def __init__(self, canvas, bacia, n=3000):
        super().__init__(canvas)
        self.canvas, self.b = canvas, bacia
        self.setZValue(1000)
        b = bacia
        self.todos = np.flatnonzero(b.mask.ravel()); self.rios = np.flatnonzero((b.mask & (b.acc >= 50)).ravel()); self.valid = self.todos
        self.down = b.down
        acc = b.acc.ravel()
        # passos por quadro conforme a velocidade: encosta 0,3 m/s, arroio 1,0, rio 1,5 (proporcao do simulador)
        self.passo = np.where(acc >= 50, 1.5, np.where(acc >= 1, 1.0, 0.3)).astype(np.float32)
        self.cls = np.where(acc >= 50, 2, np.where(acc >= 1, 1, 0)).astype(np.int8)
        self.gx = (np.arange(b.W) + 0.5) * b.gt[1] + b.gt[0]
        self.gy = (np.arange(b.H) + 0.5) * b.gt[5] + b.gt[3]
        self.n = n; self.af = None; self._novo_af()
        self.idx = self._nascer(n); self.prev = self.idx.copy(); self.acum = np.random.rand(n).astype(np.float32); self.idade = np.random.randint(0, 200, n)
        self.timer = QTimer(); self.timer.timeout.connect(self.passo_quadro)
        canvas.extentsChanged.connect(self._novo_af)

    def _novo_af(self):
        self.af = _Afim(self.canvas)
        x0, x1, y0, y1 = self.af.vis; b = self.b
        c0, c1 = int((x0 - b.gt[0]) / b.gt[1]), int((x1 - b.gt[0]) / b.gt[1]); r0, r1 = int((y1 - b.gt[3]) / b.gt[5]), int((y0 - b.gt[3]) / b.gt[5])
        c0, c1 = max(0, c0), min(b.W - 1, c1); r0, r1 = max(0, r0), min(b.H - 1, r1)
        if c1 <= c0 or r1 <= r0: self.pool = self.valid; return
        r, c = np.divmod(self.valid, b.W)
        dentro = (r >= r0) & (r <= r1) & (c >= c0) & (c <= c1)
        self.pool = self.valid[dentro] if dentro.sum() > 50 else self.valid
        if hasattr(self, "idx"):   # redistribui as gotas na area visivel
            self.idx = self._nascer(self.n); self.prev = self.idx.copy()

    def so_rios(self, on):
        self.valid = self.rios if on else self.todos; self._novo_af()

    def _nascer(self, k):
        return self.pool[np.random.randint(0, self.pool.size, k)]

    def definir_n(self, n):
        n = int(n)
        if n > self.n:
            self.idx = np.concatenate([self.idx, self._nascer(n - self.n)]); self.prev = np.concatenate([self.prev, self.idx[self.n:]])
            self.acum = np.concatenate([self.acum, np.random.rand(n - self.n).astype(np.float32)]); self.idade = np.concatenate([self.idade, np.zeros(n - self.n, int)])
        else:
            self.idx, self.prev, self.acum, self.idade = self.idx[:n], self.prev[:n], self.acum[:n], self.idade[:n]
        self.n = n

    def iniciar(self):
        self.timer.start(50); self.show()

    def parar(self):
        self.timer.stop(); self.hide()

    def passo_quadro(self):
        self.prev = self.idx.copy()
        self.acum += self.passo[self.idx] * 0.9
        anda = self.acum >= 1
        for _ in range(2):                      # rios podem andar ate 2 celulas por quadro
            m = anda & (self.down[self.idx] >= 0)
            self.idx = np.where(m, self.down[self.idx], self.idx)
            self.acum = np.where(anda, self.acum - 1, self.acum)
            anda = self.acum >= 1
        self.idade += 1
        fim = (self.down[self.idx] < 0) | (self.idade > 600)
        if fim.any():
            k = int(fim.sum()); self.idx[fim] = self._nascer(k); self.prev[fim] = self.idx[fim]; self.idade[fim] = 0
        self.update()

    def boundingRect(self):
        s = self.canvas.size(); return QRectF(0, 0, s.width(), s.height())

    def paint(self, p, *a):
        if self.af is None: return
        W = self.b.W
        r1, c1 = np.divmod(self.idx, W); r0, c0 = np.divmod(self.prev, W)
        x1, y1 = self.af.px(self.gx[c1], self.gy[r1]); x0, y0 = self.af.px(self.gx[c0], self.gy[r0])
        cl = self.cls[self.idx]
        p.setRenderHint(p.Antialiasing, True)
        for k, (cor, larg) in enumerate(((QColor(40, 120, 230, 210), 2.2), (QColor(20, 100, 235, 235), 2.6), (QColor(10, 60, 190, 255), 3.0))):
            m = cl == k
            if not m.any(): continue
            pen = QPen(cor); pen.setWidthF(larg); pen.setCapStyle(Qt.RoundCap); p.setPen(pen)
            xa, ya, xb, yb = x0[m], y0[m], x1[m], y1[m]
            curto = (xa == xb) & (ya == yb); xb = np.where(curto, xb + 0.8, xb)
            p.drawLines([QLineF(*v) for v in zip(xa.tolist(), ya.tolist(), xb.tolist(), yb.tolist())])


def camada_setas(bacia, canvas, alvo=30):
    """Camada de setas com a direcao do escoamento (D8) na area visivel; espacamento conforme o zoom."""
    b = bacia; af = _Afim(canvas); x0, x1, y0, y1 = af.vis
    c0, c1 = max(0, int((x0 - b.gt[0]) / 30)), min(b.W - 1, int((x1 - b.gt[0]) / 30))
    r0, r1 = max(0, int((b.gt[3] - y1) / 30)), min(b.H - 1, int((b.gt[3] - y0) / 30))
    passo = max(1, int(max(c1 - c0, 1) / alvo))
    rr, cc = np.mgrid[r0:r1 + 1:passo, c0:c1 + 1:passo]
    rr, cc = rr.ravel(), cc.ravel()
    ok = b.mask[rr, cc] & (b.code[rr, cc] > 0); rr, cc = rr[ok], cc[ok]
    lyr = QgsVectorLayer("Point?crs=EPSG:31982&field=direcao:string&field=rotacao:double&field=area_km2:double", "Direção do escoamento", "memory")
    nomes = {1: "N", 2: "NE", 3: "L", 4: "SE", 5: "S", 6: "SO", 7: "O", 8: "NO"}
    feats = []
    for r, c in zip(rr.tolist(), cc.tolist()):
        k = int(b.code[r, c]); f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(b.gt[0] + (c + 0.5) * 30, b.gt[3] - (r + 0.5) * 30)))
        f.setAttributes([nomes[k], float(ROT[k]), float(b.acc[r, c])]); feats.append(f)
    lyr.dataProvider().addFeatures(feats); lyr.updateExtents()
    sym = QgsMarkerSymbol.createSimple({"name": "filled_arrowhead", "color": "30,90,200,255", "outline_color": "255,255,255,200", "size": "2.4", "outline_width": "0.15"})
    sl = sym.symbolLayer(0)
    sl.setDataDefinedProperty(QgsSymbolLayer.PropertyAngle, QgsProperty.fromField("rotacao"))
    sl.setDataDefinedProperty(QgsSymbolLayer.PropertySize, QgsProperty.fromExpression('CASE WHEN "area_km2" >= 50 THEN 3.6 WHEN "area_km2" >= 1 THEN 3.0 ELSE 2.2 END'))
    sl.setDataDefinedProperty(QgsSymbolLayer.PropertyFillColor, QgsProperty.fromExpression(
        "CASE WHEN \"area_km2\" >= 50 THEN '20,90,220,255' WHEN \"area_km2\" >= 1 THEN '70,150,245,255' ELSE '120,120,120,170' END"))
    lyr.renderer().setSymbol(sym)
    return lyr
