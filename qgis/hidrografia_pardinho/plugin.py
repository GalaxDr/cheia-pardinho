# -*- coding: utf-8 -*-
import os
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction


class HidrografiaPardinho:
    def __init__(self, iface):
        self.iface = iface; self.doca = None; self.acao = None

    def initGui(self):
        self.acao = QAction(QIcon(os.path.join(os.path.dirname(__file__), "icone.png")), "Hidrografia Pardinho", self.iface.mainWindow())
        self.acao.setCheckable(True); self.acao.toggled.connect(self.mostrar)
        self.iface.addToolBarIcon(self.acao); self.iface.addPluginToMenu("Hidrografia Pardinho", self.acao)

    def mostrar(self, on):
        if on and self.doca is None:
            from .doca import Doca
            self.doca = Doca(self.iface)
            self.iface.addDockWidget(Qt.RightDockWidgetArea, self.doca)
            self.doca.visibilityChanged.connect(lambda v: self.acao.setChecked(v) if self.acao else None)
        if self.doca is not None:
            self.doca.setVisible(on)

    def unload(self):
        if self.doca is not None:
            self.doca.bt_ponto.setChecked(False)
            self.iface.removeDockWidget(self.doca); self.doca.deleteLater(); self.doca = None
        self.iface.removePluginMenu("Hidrografia Pardinho", self.acao); self.iface.removeToolBarIcon(self.acao); self.acao = None
