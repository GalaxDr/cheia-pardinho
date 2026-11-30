# -*- coding: utf-8 -*-
"""Calculos da hidrografia da sub-bacia do Alto-Medio Pardinho (so numpy + GDAL).

Grade de 30 m em SIRGAS 2000 / UTM 22S (EPSG:31982). Os dados vem da pasta "dados" do plugin,
gerados a partir do mesmo terreno do simulador Cheia do Pardinho.
"""
import os, json, math, tempfile, datetime, urllib.request
import numpy as np
from osgeo import gdal

gdal.UseExceptions()
PASTA = os.path.join(os.path.dirname(__file__), "dados")
CRS = "EPSG:31982"
PX_KM2 = 0.0009
# deslocamento de cada codigo D8 (1=N, 2=NE, 3=L, 4=SE, 5=S, 6=SO, 7=O, 8=NO)
DR = np.array([0, -1, -1, 0, 1, 1, 1, 0, -1]); DC = np.array([0, 0, 1, 1, 1, 0, -1, -1, -1])
USO_NOMES = {1: "Floresta", 2: "Silvicultura", 3: "Campo", 4: "Pastagem", 5: "Mosaico de usos", 6: "Lavoura", 7: "Área urbana", 8: "Água"}
# SCS Curva-Numero, umidade normal (AMC II); grupos hidrologicos A, B, C, D
CN = {1: [30, 55, 70, 77], 2: [36, 60, 73, 79], 3: [39, 61, 74, 80], 4: [49, 69, 79, 84], 5: [61, 73, 81, 85], 6: [67, 78, 85, 89], 7: [77, 85, 90, 92], 8: [98, 98, 98, 98]}
CN_CONS = {5: [55, 69, 78, 82], 6: [62, 71, 78, 81]}
CN_PASTO = [39, 61, 74, 80]

DC_URL = "https://redehidrometeorologica.defesacivil.rs.gov.br/graphql"
Q_TAGS = """query Tags_data {
  tags_data(clients: ["casa-militar-defesa-civil-rs"]) {
    qualle_meteorologia {
      codigo
      name { prefix general local }
      show
      timestamp
      position { bacia latitude longitude regiao altitude filtros { outros { crepdec { nome { value } codigo { value } } } } }
      data {
        rio { rio_alarmes { inundacao { ativo { value } status { value } } } rio_nome { value } rio_nivel { value } rio_nivel_tendencia { value } rio_area_drenagem { value } homologacao { relacao { valido { value } } } }
        chuva { acumulado { min005 { value } h001 { value } h003 { value } h006 { value } h012 { value } h024 { value } h048 { value } h168 { value } } homologacao { relacao { valido { value } } } }
        pressaoatmos { atual { value } historico { diaanterior { media { value } } diaatual { media { value } } } tendencia { value } homologacao { relacao { valido { value } } } }
        senstermica { atual { value } historico { diaatual { media { value } } diaanterior { media { value } } } tendencia { value } homologacao { relacao { valido { value } } } }
        radiacaosolar { atual { value } homologacao { relacao { valido { value } } } }
        temperatura { atual { value } historico { diaanterior { media { value } } diaatual { media { value } maxima { value } minima { value } } } tendencia { value } homologacao { relacao { valido { value } } } }
        umidade { atual { value } historico { diaanterior { media { value } } diaatual { media { value } } } tendencia { value } homologacao { relacao { valido { value } } } }
        vento { direcao { value } velocidade_maxima { value } velocidade_media { value } homologacao { relacao { valido { value } } } }
      }
      type
      filter { relacao { tem_chuva_acumulada tem_nivel_do_rio tem_pressao_atmosferica tem_sensacao_termica tem_umidade tem_vazao_do_rio tem_vento } }
      resource { estacao { estado { manutencao { value } } } }
    }
    proximaAtualizacaoEm
  }
}"""
Q_HIST = """query Historic($stationCode: String!, $startDate: String!, $endDate: String!, $interval: QueryInterval) {
  historic(
    system: Qualle_Hidrometeorologia
    client: "casa-militar-defesa-civil-rs"
    stationCode: $stationCode
    startDate: $startDate
    endDate: $endDate
    interval: $interval
    opts: { ordenacao: ASC }
  )
}"""
ALVOS = [("sinimbu", "Sinimbu", -29.5361, -52.5233), ("santa cruz do sul", "Santa Cruz do Sul", -29.7178, -52.4258)]


def _ler(nome):
    ds = gdal.Open(os.path.join(PASTA, nome + ".tif"))
    return ds.GetRasterBand(1).ReadAsArray(), ds.GetGeoTransform()


class Bacia:
    def __init__(self):
        self.code, self.gt = _ler("d8")
        self.H, self.W = self.code.shape
        self.acc = _ler("area_drenada_km2")[0].astype(np.float32)
        tt = _ler("tempo_foz")[0]
        self.mask = tt != 255
        self.chega = self.mask & (tt <= 252)          # celulas que chegam na foz
        self.tt = np.where(self.chega, tt, 0).astype(np.int16)  # decimos de hora
        self.hand = {"rios": _ler("hand_rios")[0].astype(np.float32), "arroios": _ler("hand_arroios")[0].astype(np.float32)}
        self.uso = _ler("uso")[0].astype(np.int16)
        self.solo = _ler("grupo_solo")[0].astype(np.int16)
        self.regiao = _ler("regiao")[0].astype(np.int16)
        self.canal = np.where(self.mask & (self.acc >= 50), 2, np.where(self.mask & (self.acc >= 1), 1, 0)).astype(np.int8)
        N = self.H * self.W
        # vizinho a jusante de cada celula (-1 = fim)
        r, c = np.divmod(np.arange(N), self.W)
        k = self.code.ravel().astype(np.int64)
        rr, cc = r + DR[k], c + DC[k]
        ok = (k > 0) & (rr >= 0) & (rr < self.H) & (cc >= 0) & (cc < self.W)
        dn = np.full(N, -1, np.int64); dn[ok] = rr[ok] * self.W + cc[ok]
        dn[ok] = np.where(self.mask.ravel()[dn[ok]], dn[ok], -1)
        dn[~self.mask.ravel()] = -1
        self.down = dn
        # filhos (montante) de cada celula em formato CSR, para buscar a area de contribuicao
        tem = np.flatnonzero(dn >= 0)
        ordem = tem[np.argsort(dn[tem], kind="stable")]
        self.filhos = ordem
        cont = np.bincount(dn[tem], minlength=N)
        self.ptr = np.concatenate([[0], np.cumsum(cont)])
        self.foz = int(np.argmax(np.where(self.mask, self.acc, -1)))
        self.area_bacia = self.mask.sum() * PX_KM2
        # faixa de 30 m dos dois lados dos cursos d'agua (>= 1 km2)
        ch = self.canal > 0; app = ch.copy()
        for a in (-1, 0, 1):
            for b in (-1, 0, 1):
                app |= np.roll(np.roll(ch, a, 0), b, 1)
        self.app = app & self.mask
        self._ord = {}

    # ---------- coordenadas
    def celula(self, x, y):
        g = self.gt; c = int((x - g[0]) / g[1]); r = int((y - g[3]) / g[5])
        return (r, c) if 0 <= r < self.H and 0 <= c < self.W else None

    def centro(self, i):
        r, c = divmod(int(i), self.W); g = self.gt
        return g[0] + (c + 0.5) * g[1], g[3] + (r + 0.5) * g[5]

    def encaixar(self, x, y, raio_m=150.0):
        """Celula de curso d'agua (>= 1 km2) mais proxima do clique, ate raio_m; senao a propria celula."""
        rc = self.celula(x, y)
        if rc is None: return None
        r0, c0 = rc; R = int(raio_m / 30) + 1
        a, b = max(0, r0 - R), min(self.H, r0 + R + 1); c, d = max(0, c0 - R), min(self.W, c0 + R + 1)
        sub = self.canal[a:b, c:d] > 0
        if sub.any():
            rr, cc = np.nonzero(sub); dist = (rr + a - r0) ** 2 + (cc + c - c0) ** 2
            k = np.argmin(dist)
            if dist[k] * 900 <= raio_m ** 2: return int((rr[k] + a) * self.W + cc[k] + c)
        return int(r0 * self.W + c0) if self.mask[r0, c0] else None

    # ---------- montante e jusante
    def montante(self, i):
        """Mascara (vetor) das celulas que escoam para i, incluindo i."""
        sel = np.zeros(self.H * self.W, bool); sel[i] = True
        fr = np.array([i], np.int64)
        while fr.size:
            ini, fim = self.ptr[fr], self.ptr[fr + 1]
            n = fim - ini
            if n.sum() == 0: break
            idx = np.repeat(ini - np.concatenate([[0], np.cumsum(n)[:-1]]), n) + np.arange(n.sum())
            fr = self.filhos[idx]; sel[fr] = True
        return sel

    def jusante(self, i):
        pts = [int(i)]; c = int(i)
        while self.down[c] >= 0 and len(pts) < 20000:
            c = int(self.down[c]); pts.append(c)
        return pts

    def comprimento_m(self, pts):
        r, c = np.divmod(np.asarray(pts), self.W)
        return float(np.hypot(np.diff(r), np.diff(c)).sum() * 30)

    # ---------- cheia
    def area_cheia(self, nivel, ref="rios"):
        """km2 alagados fora do leito para um nivel (m) acima do rio."""
        if ref not in self._ord:
            h = self.hand[ref]; leito = self.canal == 2 if ref == "rios" else self.canal > 0
            v = h[self.mask & np.isfinite(h) & (h > -9000) & ~leito]
            self._ord[ref] = np.sort(np.round(np.maximum(v, 0) * 10))
        if nivel <= 0: return 0.0
        return np.searchsorted(self._ord[ref], round(nivel * 10), side="right") * PX_KM2

    def profundidade(self, nivel_px, ref="rios"):
        """Profundidade (m) para um nivel por celula (escalar ou matriz); NaN onde nao alaga."""
        h = np.maximum(self.hand[ref], 0); h10 = np.round(h * 10); n10 = np.round(np.asarray(nivel_px) * 10)
        ok = self.mask & (self.hand[ref] > -9000) & (n10 > 0) & (h10 <= n10)
        return np.where(ok, np.asarray(nivel_px) - h, np.nan).astype(np.float32)

    def nivel_interpolado(self, estacoes):
        """estacoes: [(tt_decimos, subida_m)] -> nivel por celula interpolado ao longo do tempo ate a foz."""
        est = sorted(estacoes, key=lambda e: -e[0])
        if not est: return None
        if len(est) == 1: return np.full((self.H, self.W), est[0][1], np.float32)
        (ta, ra), (tb, rb) = est[0], est[-1]
        t = self.tt.astype(np.float32)
        f = np.clip((t - tb) / max(ta - tb, 1e-6), 0, 1)
        return (rb + (ra - rb) * f).astype(np.float32)

    def tt_perto(self, i, raio=15):
        r0, c0 = divmod(int(i), self.W); best, bd = None, 1e18
        for a in range(-raio, raio + 1):
            for b in range(-raio, raio + 1):
                r, c = r0 + a, c0 + b
                if 0 <= r < self.H and 0 <= c < self.W and self.chega[r, c]:
                    d = a * a + b * b - self.acc[r, c] * 20   # prefere o canal
                    if d < bd: bd, best = d, (r, c)
        return int(self.tt[best]) if best else None

    # ---------- chuva e escoamento
    def escoamento(self, chuva_mm, umidade=2, conserv=False, mata=False, pasto=False):
        """Lamina escoada (mm) por celula, metodo SCS Curva-Numero."""
        cn = np.zeros((self.H, self.W), np.float32)
        uso = self.uso.copy()
        if mata: uso = np.where(self.app & (uso != 7) & (uso != 8), 1, uso)
        for u in range(1, 9):
            tab = CN[u]
            if conserv and u in CN_CONS: tab = CN_CONS[u]
            if pasto and u == 4: tab = CN_PASTO
            for g in range(1, 5): cn[(uso == u) & (self.solo == g)] = tab[g - 1]
        cn[self.mask & (cn == 0)] = 74
        if umidade == 1: cn = cn / (2.281 - 0.01281 * cn)
        elif umidade == 3: cn = cn / (0.427 + 0.00573 * cn)
        cn = np.minimum(np.maximum(cn, 1), 99)
        S = 25400 / cn - 254; Ia = 0.2 * S
        q = np.where(chuva_mm > Ia, (chuva_mm - Ia) ** 2 / (chuva_mm + 0.8 * S), 0)
        return np.where(self.mask, q, 0).astype(np.float32)

    def hidrograma(self, q_mm, sel=None, ponto=None):
        """Vazao (m3/s) a cada 0,1 h para uma chuva de 1 h (metodo tempo-area)."""
        m = self.chega if sel is None else (sel.reshape(self.H, self.W) & self.chega)
        t0 = 0 if ponto is None else int(self.tt.ravel()[ponto])
        bins = np.clip(self.tt[m] - t0, 0, None)
        vol = np.bincount(bins, weights=q_mm[m] * 0.9, minlength=270)   # m3 por faixa de 0,1 h
        cs = np.concatenate([[0], np.cumsum(vol)])
        k = np.arange(vol.size); Q = (cs[k + 1] - cs[np.maximum(k - 9, 0)]) / 3600
        return Q, vol

    def contrib_regioes(self, q_mm, Q):
        tp = int(np.argmax(Q)); jan = self.chega & (self.tt > tp - 10) & (self.tt <= tp)
        v = np.bincount(self.regiao[jan], weights=q_mm[jan] * 0.9, minlength=32)
        tot = v.sum()
        return sorted([(int(r), float(v[r] / tot * 100)) for r in np.flatnonzero(v)], key=lambda x: -x[1]), tp

    # ---------- saida em GeoTIFF temporario
    def salvar_tif(self, arr, nome, nodata=np.nan):
        p = os.path.join(tempfile.gettempdir(), f"hidrografia_pardinho_{nome}_{datetime.datetime.now():%H%M%S%f}.tif")
        drv = gdal.GetDriverByName("GTiff")
        ds = drv.Create(p, self.W, self.H, 1, gdal.GDT_Float32, ["COMPRESS=DEFLATE", "TILED=YES"])
        ds.SetGeoTransform(self.gt)
        from osgeo import osr
        s = osr.SpatialReference(); s.ImportFromEPSG(31982); ds.SetProjection(s.ExportToWkt())
        b = ds.GetRasterBand(1); b.SetNoDataValue(float(nodata) if not np.isnan(nodata) else float("nan"))
        b.WriteArray(np.where(np.isfinite(arr), arr, nodata).astype(np.float32)); ds = None
        return p


# ---------- Defesa Civil RS (consulta direta: no QGIS nao ha bloqueio de CORS)
def _post(body, timeout=30):
    # dentro do QGIS usa a rede do proprio QGIS (respeita proxy e certificados configurados)
    try:
        from qgis.core import QgsBlockingNetworkRequest
        from qgis.PyQt.QtNetwork import QNetworkRequest
        from qgis.PyQt.QtCore import QUrl, QByteArray
        rq = QNetworkRequest(QUrl(DC_URL)); rq.setHeader(QNetworkRequest.ContentTypeHeader, "application/json")
        br = QgsBlockingNetworkRequest()
        if br.post(rq, QByteArray(json.dumps(body).encode())) != QgsBlockingNetworkRequest.NoError:
            raise RuntimeError(br.errorMessage())
        j = json.loads(bytes(br.reply().content()).decode())
        if j.get("errors"): raise RuntimeError(j["errors"][0].get("message", "erro da API"))
        return j["data"]
    except ImportError:
        pass
    req = urllib.request.Request(DC_URL, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", "User-Agent": "QGIS hidrografia-pardinho"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        j = json.loads(r.read().decode())
    if j.get("errors"): raise RuntimeError(j["errors"][0].get("message", "erro da API"))
    return j["data"]


def _sem(t):
    import unicodedata
    return "".join(ch for ch in unicodedata.normalize("NFD", str(t or "")) if unicodedata.category(ch) != "Mn").lower()


def _v(o):
    try:
        return float(o["value"]) if o and o.get("value") is not None else None
    except (TypeError, ValueError):
        return None


def _dt(d):
    b = d - datetime.timedelta(hours=3)  # horario de Brasilia
    return b.strftime("%Y-%m-%d %H:%M:00")


def estacoes_defesa_civil(post=_post):
    """Sinimbu e Santa Cruz do Sul: nivel atual e menor nivel dos ultimos 30 dias."""
    lst = post({"query": Q_TAGS})["tags_data"]["qualle_meteorologia"]
    def dist(a, b, c, d):
        x = (d - b) * math.pi / 180 * math.cos((a + c) / 2 * math.pi / 180); y = (c - a) * math.pi / 180
        return 6371 * math.hypot(x, y)
    out = []
    for chave, cidade, la, lo in ALVOS:
        cands = []
        for e in lst:
            pos = e.get("position") or {}
            try: lat, lon = float(pos.get("latitude")), float(pos.get("longitude"))
            except (TypeError, ValueError): continue
            nome = _sem(" ".join(str(x) for x in [(e.get("name") or {}).get("prefix"), (e.get("name") or {}).get("general"), (e.get("name") or {}).get("local")]))
            if "venancio" in nome: continue
            rio = bool(((e.get("filter") or {}).get("relacao") or {}).get("tem_nivel_do_rio"))
            dk = dist(la, lo, lat, lon)
            if chave in nome or dk <= 15: cands.append((not rio, chave not in nome, dk, e, lat, lon))
        if not cands: continue
        cands.sort(key=lambda t: t[:3]); e, lat, lon = cands[0][3], cands[0][4], cands[0][5]
        rio = ((e.get("data") or {}).get("rio") or {})
        nivel = _v(rio.get("rio_nivel"))
        if nivel is None: continue
        agora = datetime.datetime.utcnow()
        h = post({"query": Q_HIST, "variables": {"stationCode": e["codigo"], "startDate": _dt(agora - datetime.timedelta(days=30)), "endDate": _dt(agora), "interval": "HOUR_1"}})
        itens = ((h.get("historic") or {}).get("items")) or []
        nv = [float(x["rio_nivel"]) for x in itens if x.get("rio_nivel") is not None]
        base = min(nv) if nv else nivel
        out.append({"cidade": cidade, "codigo": e["codigo"], "nome": (e.get("name") or {}).get("general") or cidade, "lat": lat, "lon": lon,
                    "nivel": nivel, "normal": base, "subida": max(0.0, nivel - base), "hora": e.get("timestamp")})
    return out
