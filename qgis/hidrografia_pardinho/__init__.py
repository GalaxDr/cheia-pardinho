# -*- coding: utf-8 -*-
def classFactory(iface):
    from .plugin import HidrografiaPardinho
    return HidrografiaPardinho(iface)
