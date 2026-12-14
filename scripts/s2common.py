"""Shared Sentinel-2 helpers: common map grid, STAC search, band reading over HTTP (no login).

Imagery: Copernicus Sentinel-2 L2A Collection 1, via Element 84 Earth Search on AWS Open Data.
"""
import os
os.environ.update({
    "AWS_NO_SIGN_REQUEST": "YES", "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif", "GDAL_HTTP_MULTIPLEX": "YES",
    "GDAL_HTTP_MAX_RETRY": "4", "GDAL_HTTP_RETRY_DELAY": "2", "VSI_CACHE": "TRUE",
})
import numpy as np, rasterio
from rasterio.vrt import WarpedVRT
from rasterio.enums import Resampling
from rasterio.transform import from_origin
from pyproj import Transformer
from collections import defaultdict

BBOX = (-7.33, 53.18, -6.77, 53.51)  # west, south, east, north (lon/lat)
CRS = "EPSG:32629"
_t = Transformer.from_crs(4326, CRS, always_xy=True).transform
_xs, _ys = zip(*[_t(x, y) for x in BBOX[0::2] for y in BBOX[1::2]])
X0, X1, Y0, Y1 = min(_xs), max(_xs), min(_ys), max(_ys)


def grid(res):
    w, h = int((X1 - X0) // res), int((Y1 - Y0) // res)
    return from_origin(X0, Y1, res, res), w, h


def search(start="2018-01-01", end="2026-12-14", cloud=40):
    from pystac_client import Client
    c = Client.open("https://earth-search.aws.element84.com/v1")
    items = list(c.search(collections=["sentinel-2-c1-l2a"], bbox=list(BBOX), datetime=f"{start}/{end}",
                          query={"eo:cloud_cover": {"lt": cloud}}, max_items=5000).items())
    by_date = defaultdict(list)
    for it in items:
        by_date[it.datetime.strftime("%Y-%m-%d")].append(it)
    return dict(sorted(by_date.items()))


def read(href, res, bands=None, resampling=Resampling.average, dtype=None, g=None):
    """Read an asset onto the common grid (or g=(transform, w, h)). Returns (bands, h, w); 0 = no data."""
    tr, w, h = g or grid(res)
    with rasterio.open(href) as src:
        with WarpedVRT(src, crs=CRS, transform=tr, width=w, height=h, resampling=resampling,
                       src_nodata=0, nodata=0) as vrt:
            return vrt.read(bands)


def mosaic(items, asset, res, **kw):
    """Read the same asset from each tile of one date and fill gaps."""
    out = None
    for it in items:
        a = read(it.assets[asset].href, res, **kw)
        if out is None:
            out = a
        else:
            m = (out == 0) & (a != 0)
            out[m] = a[m]
    return out


def reflect(arr):
    """uint16 DN -> reflectance (Collection 1: scale 1e-4, offset -0.1); NaN for nodata."""
    r = arr.astype("float32") * 1e-4 - 0.1
    r[arr == 0] = np.nan
    return r
