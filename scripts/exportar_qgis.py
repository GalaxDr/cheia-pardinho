# Exporta os dados do simulador Cheia do Pardinho para o QGIS (GeoTIFF + GeoPackage, SIRGAS 2000 / UTM 22S)
import sys, os, json, sqlite3, zipfile, numpy as np, rasterio
from rasterio.features import shapes
from PIL import Image
import geopandas as gpd
from shapely.geometry import shape, LineString, Point
from shapely.ops import unary_union

INUND, OUT = sys.argv[1], sys.argv[2]
REGZIP = sys.argv[3] if len(sys.argv) > 3 else None
os.makedirs(OUT + "/rasters", exist_ok=True)
SITE, WORK = INUND + "/site", INUND + "/work"
ref = rasterio.open(WORK + "/dem_nd.tif"); T = ref.transform; CRS = ref.crs; H, W = ref.shape
z = ref.read(1).astype("float32"); valid = z > -9000
f = np.array(Image.open(SITE + "/fluxo.png").convert("RGB")).astype(np.int32)
dd = np.array(Image.open(SITE + "/dados.png").convert("RGB")).astype(np.int32)
so = np.array(Image.open(SITE + "/solo.png").convert("RGB")).astype(np.int32)[..., 0]
meta = json.load(open(SITE + "/meta.json", encoding="utf-8"))
mask = valid
code, tt = f[..., 0], f[..., 2]
uso = dd[..., 2] & 15; canal = dd[..., 2] >> 4
acc_km2 = np.load(WORK + "/acc.npy") * 900 / 1e6
hand_r = np.load(WORK + "/hand_rios.npy"); hand_a = np.load(WORK + "/hand_arroios.npy")
ND = -9999.0

def salvar(nome, arr, dtype="float32", nodata=ND, qml=None):
    p = f"{OUT}/rasters/{nome}.tif"
    with rasterio.open(p, "w", driver="GTiff", height=H, width=W, count=1, dtype=dtype, crs=CRS, transform=T,
                       nodata=nodata, compress="deflate", predictor=2 if dtype.startswith("float") else 1, tiled=True) as d:
        d.write(arr.astype(dtype), 1)
    if qml: open(p[:-4] + ".qml", "w", encoding="utf-8").write(qml)
    print("raster", nome)

def qml_rampa(minv, maxv, cores, rotulo=""):
    itens = "".join(f'<item alpha="255" value="{minv + (maxv - minv) * k / (len(cores) - 1):.3f}" color="{c}" label="{minv + (maxv - minv) * k / (len(cores) - 1):.1f}{rotulo}"/>' for k, c in enumerate(cores))
    return f'''<!DOCTYPE qgis><qgis version="3.28"><pipe><rasterrenderer type="singlebandpseudocolor" band="1" opacity="0.8" classificationMin="{minv}" classificationMax="{maxv}">
<rastershader><colorrampshader colorRampType="INTERPOLATED" classificationMode="1" clip="0">{itens}</colorrampshader></rastershader></rasterrenderer></pipe></qgis>'''

def qml_classes(classes, opac=1.0):
    itens = "".join(f'<paletteEntry value="{v}" color="{c}" label="{l}" alpha="255"/>' for v, c, l in classes)
    return f'''<!DOCTYPE qgis><qgis version="3.28"><pipe><rasterrenderer type="paletted" band="1" opacity="{opac}"><colorPalette>{itens}</colorPalette></rasterrenderer></pipe></qgis>'''

AZUIS = ["#c6e6ff", "#7fbfff", "#3f8fe8", "#1f5fbf", "#0b2f80"]
# ---------------- rasters
t_h = np.where(mask & (tt <= 252), tt / 10.0, ND).astype("float32")
t_h[mask & (tt == 253)] = -1.0
salvar("tempo_ate_foz_h", t_h, qml=qml_rampa(0, 25, ["#fff3b0", "#f4a259", "#d1495b", "#6a1b4d"], " h").replace(
    '<item alpha="255" value="0.000"', '<item alpha="255" value="-1" color="#9e9e9e" label="escoa para fora da bacia"/><item alpha="255" value="0.000"'))
salvar("area_drenada_km2", np.where(mask, acc_km2, ND))
salvar("direcao_d8", np.where(mask, code, 0), "uint8", 0,
       qml_classes([(k, c, n) for k, c, n in zip(range(1, 9), ["#e41a1c", "#ff7f00", "#ffff33", "#4daf4a", "#377eb8", "#984ea3", "#a65628", "#f781bf"],
                                                               ["N", "NE", "L", "SE", "S", "SO", "O", "NO"])]))
salvar("hand_rios_principais_m", np.where(mask & np.isfinite(hand_r), np.maximum(hand_r, 0), ND), qml=qml_rampa(0, 30, ["#08306b", "#6baed6", "#f7fbff"], " m"))
salvar("hand_todos_arroios_m", np.where(mask & np.isfinite(hand_a), np.maximum(hand_a, 0), ND), qml=qml_rampa(0, 30, ["#08306b", "#6baed6", "#f7fbff"], " m"))
USO = [(1, "#1f8d49", "Floresta"), (2, "#7a6c00", "Silvicultura"), (3, "#d6bc74", "Campo"), (4, "#edde8e", "Pastagem"),
       (5, "#ffefc3", "Mosaico de usos"), (6, "#f54ca9", "Lavoura"), (7, "#d4271e", "Área urbana"), (8, "#2532e4", "Água")]
salvar("uso_grupo", np.where(mask, uso, 0), "uint8", 0, qml_classes(USO))
salvar("grupo_hidrologico_solo", np.where(mask, so, 0), "uint8", 0,
       qml_classes([(1, "#a6dba0", "A"), (2, "#5aae61", "B"), (3, "#d9a441", "C"), (4, "#a6611a", "D")]))
CN = {1: [30, 55, 70, 77], 2: [36, 60, 73, 79], 3: [39, 61, 74, 80], 4: [49, 69, 79, 84], 5: [61, 73, 81, 85], 6: [67, 78, 85, 89], 7: [77, 85, 90, 92], 8: [98, 98, 98, 98]}
cn = np.zeros((H, W), "float32")
for u, tab in CN.items():
    for g in range(1, 5): cn[(uso == u) & (so == g)] = tab[g - 1]
cn[mask & (cn == 0)] = 74
cn = np.where(mask, cn, ND)
salvar("curva_numero_amc2", cn, qml=qml_rampa(30, 98, ["#1a9641", "#ffffbf", "#d7191c"]))
P = 60.0; S = 25400 / np.maximum(np.where(mask, cn, 74), 1) - 254; Ia = 0.2 * S
q = np.where(P > Ia, (P - Ia) ** 2 / (P + 0.8 * S), 0)
salvar("escoamento_chuva_60mm_mm", np.where(mask, q, ND), qml=qml_rampa(0, 40, ["#ffffcc", "#41b6c4", "#253494"], " mm"))
NIVEIS = [1, 2, 3, 5, 10]
for n in NIVEIS:
    prof = np.where(mask & np.isfinite(hand_r) & (np.round(np.maximum(hand_r, 0) * 10) <= n * 10), n - np.maximum(hand_r, 0), ND)
    salvar(f"cheia_{n}m_profundidade_m", prof, qml=qml_rampa(0, n, AZUIS, " m"))

# ---------------- vetores
camadas = {}
def xy(c, r): return T * (c, r)
# contorno
geoms = [shape(g) for g, v in shapes(mask.astype("uint8"), mask=mask, transform=T) if v == 1]
bacia = unary_union(geoms)
camadas["contorno_bacia"] = gpd.GeoDataFrame({"nome": ["Sub-bacia Alto-Médio Pardinho (G090_08)"], "area_km2": [round(bacia.area / 1e6, 1)]}, geometry=[bacia], crs=CRS)
# drenagem: trechos entre confluencias seguindo o D8 do simulador
DR = [0, -1, -1, 0, 1, 1, 1, 0, -1]; DC = [0, 0, 1, 1, 1, 0, -1, -1, -1]
ch = mask & (acc_km2 >= 1.0)
idx = np.flatnonzero(ch.ravel()); down = {}
for i in idx:
    r, c = divmod(int(i), W); k = int(code[r, c])
    if k:
        rr, cc = r + DR[k], c + DC[k]
        if 0 <= rr < H and 0 <= cc < W and ch[rr, cc]: down[int(i)] = rr * W + cc
nup = {}
for a, b in down.items(): nup[b] = nup.get(b, 0) + 1
inicios = [int(i) for i in idx if nup.get(int(i), 0) != 1]
linhas = []
for s in inicios:
    pts = [s]; c = s
    while c in down:
        c = down[c]; pts.append(c)
        if nup.get(c, 0) != 1: break
    if len(pts) < 2: continue
    coords = [xy(p % W + 0.5, p // W + 0.5) for p in pts]
    a_max = float(acc_km2.ravel()[pts[-2]])
    linhas.append({"classe": "rio principal" if a_max >= 50 else "arroio", "area_drenada_km2": round(a_max, 2),
                   "tempo_ate_foz_h": round(float(tt.ravel()[pts[0]]) / 10, 1) if tt.ravel()[pts[0]] <= 252 else None, "geometry": LineString(coords)})
camadas["drenagem"] = gpd.GeoDataFrame(linhas, crs=CRS)
print("trechos de drenagem", len(linhas))
# manchas de cheia
for n in NIVEIS:
    m = (mask & np.isfinite(hand_r) & (np.round(np.maximum(hand_r, 0) * 10) <= n * 10)).astype("uint8")
    g = unary_union([shape(gg) for gg, v in shapes(m, mask=m.astype(bool), transform=T) if v == 1])
    leito = (m.astype(bool) & (canal == 2)).sum() * 900 / 1e6
    camadas.setdefault("manchas_cheia", []).append({"nivel_m": n, "area_km2": round(g.area / 1e6, 2), "area_sem_leito_km2": round(g.area / 1e6 - leito, 2), "geometry": g.simplify(15)})
camadas["manchas_cheia"] = gpd.GeoDataFrame(camadas["manchas_cheia"], crs=CRS)
# pontos
pc = [{"nome": p["n"], "geometry": Point(xy(*p["xy"]))} for p in meta["pontos"].get("coleta", [])]
camadas["pontos_coleta"] = gpd.GeoDataFrame(pc, crs=CRS)
tr = [{"nome": p["n"], "geometry": Point(xy(*p["xy"]))} for p in meta["pontos"].get("trechos", [])]
if tr: camadas["trechos_revitalizar"] = gpd.GeoDataFrame(tr, crs=CRS)
foz = meta["fluxo"]["foz"]
camadas["foz"] = gpd.GeoDataFrame([{"nome": "Foz", "geometry": Point(xy(foz % W + 0.5, foz // W + 0.5))}], crs=CRS)
est = [("Sinimbu (Defesa Civil RS, posição aproximada)", -29.5361, -52.5233), ("Santa Cruz do Sul (Defesa Civil RS, posição aproximada)", -29.7178, -52.4258)]
camadas["estacoes_defesa_civil"] = gpd.GeoDataFrame([{"nome": n} for n, _, _ in est], geometry=[Point(lo, la) for _, la, lo in est], crs="EPSG:4326").to_crs(CRS)
# regioes homogeneas suavizadas
if REGZIP:
    with zipfile.ZipFile(REGZIP) as zf:
        nome = [n for n in zf.namelist() if n.endswith(".gpkg")][0]; zf.extract(nome, "/tmp/claude-0/-home-claude/90be4646-82dd-58c7-b8f3-8ce0552ee274/scratchpad/regtmp")
    rg = gpd.read_file("/tmp/claude-0/-home-claude/90be4646-82dd-58c7-b8f3-8ce0552ee274/scratchpad/regtmp/" + nome, layer="regioes_suavizadas").to_crs(CRS)
    camadas["regioes_homogeneas"] = rg

GP = OUT + "/cheia_pardinho.gpkg"
if os.path.exists(GP): os.remove(GP)
ordem = ["manchas_cheia", "regioes_homogeneas", "contorno_bacia", "drenagem", "trechos_revitalizar", "pontos_coleta", "estacoes_defesa_civil", "foz"]
for k in ordem:
    if k in camadas: camadas[k].to_file(GP, layer=k, driver="GPKG"); print("camada", k, len(camadas[k]))

# estilos embutidos (tabela layer_styles, lida pelo QGIS ao abrir a camada)
def sym_linha(cor, larg): return f'<symbol type="line" name="0" alpha="1"><layer class="SimpleLine"><Option type="Map"><Option name="line_color" value="{cor}" type="QString"/><Option name="line_width" value="{larg}" type="QString"/><Option name="capstyle" value="round" type="QString"/><Option name="joinstyle" value="round" type="QString"/></Option></layer></symbol>'
def sym_pol(fill, borda, larg="0.4"): return f'<symbol type="fill" name="0" alpha="1"><layer class="SimpleFill"><Option type="Map"><Option name="color" value="{fill}" type="QString"/><Option name="outline_color" value="{borda}" type="QString"/><Option name="outline_width" value="{larg}" type="QString"/><Option name="style" value="{"no" if fill == "none" else "solid"}" type="QString"/></Option></layer></symbol>'
def sym_pt(cor, forma="circle", tam="3"): return f'<symbol type="marker" name="0" alpha="1"><layer class="SimpleMarker"><Option type="Map"><Option name="color" value="{cor}" type="QString"/><Option name="name" value="{forma}" type="QString"/><Option name="size" value="{tam}" type="QString"/><Option name="outline_color" value="35,35,35,255" type="QString"/></Option></layer></symbol>'
def rot(campo): return f'<labeling type="simple"><settings><text-style fieldName="{campo}" fontSize="8" textColor="20,20,20,255"><text-buffer bufferDraw="1" bufferSize="0.8" bufferColor="255,255,255,255"/></text-style><placement placement="1" dist="1"/></settings></labeling>'
def qml(renderer, labels=""):
    return f'<!DOCTYPE qgis><qgis version="3.28" styleCategories="AllStyleCategories">{renderer}{labels}</qgis>'
def single(sym): return f'<renderer-v2 type="singleSymbol"><symbols>{sym}</symbols></renderer-v2>'
def categ(campo, cats):
    c = "".join(f'<category value="{v}" symbol="{k}" label="{l}" render="true"/>' for k, (v, l, _) in enumerate(cats))
    s = "".join(sym.replace('name="0"', f'name="{k}"', 1) for k, (_, _, sym) in enumerate(cats))
    return f'<renderer-v2 type="categorizedSymbol" attr="{campo}"><categories>{c}</categories><symbols>{s}</symbols></renderer-v2>'
ESTILOS = {
    "drenagem": qml(categ("classe", [("rio principal", "Rio principal (≥ 50 km²)", sym_linha("31,95,191,255", "0.9")), ("arroio", "Arroio (≥ 1 km²)", sym_linha("90,160,230,255", "0.3"))])),
    "manchas_cheia": qml(categ("nivel_m", [(n, f"{n} m acima do rio", sym_pol(c, "none", "0")) for n, c in zip(NIVEIS[::-1], ["198,230,255,140", "127,191,255,150", "63,143,232,160", "31,95,191,170", "11,47,128,180"])])),
    "contorno_bacia": qml(single(sym_pol("none", "20,20,20,255", "0.6"))),
    "regioes_homogeneas": qml(single(sym_pol("none", "90,90,90,255", "0.35"))),
    "pontos_coleta": qml(single(sym_pt("255,255,255,255", "circle", "3")), rot("nome")),
    "trechos_revitalizar": qml(single(sym_pt("245,166,35,255", "diamond", "3")), rot("nome")),
    "estacoes_defesa_civil": qml(single(sym_pt("105,168,47,255", "square", "3.6")), rot("nome")),
    "foz": qml(single(sym_pt("220,30,30,255", "triangle", "4")), rot("nome")),
}
con = sqlite3.connect(GP)
con.execute("""CREATE TABLE IF NOT EXISTS layer_styles (id INTEGER PRIMARY KEY AUTOINCREMENT, f_table_catalog TEXT(256), f_table_schema TEXT(256),
 f_table_name TEXT(256), f_geometry_column TEXT(256), styleName TEXT(30), styleQML TEXT, styleSLD TEXT, useAsDefault BOOLEAN, description TEXT,
 owner TEXT(30), ui TEXT(30), update_time DATETIME DEFAULT CURRENT_TIMESTAMP)""")
for k, s in ESTILOS.items():
    if k in camadas:
        con.execute("INSERT INTO layer_styles (f_table_catalog,f_table_schema,f_table_name,f_geometry_column,styleName,styleQML,styleSLD,useAsDefault,description,owner) VALUES ('','',?, 'geom', ?, ?, '', 1, 'Cheia do Pardinho', '')", (k, k, s))
con.commit(); con.close()
print("ok")
