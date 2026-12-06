# Southern Goldfields research pack

Covers Southern Cross, Marvel Loch, Kambalda and Norseman between 119.0° and 122.85° east and 31.0° and 33.0° south. Download it in GeoGoose through Research layers → Offline packs. The Eastern Goldfields pack remains available.

The regional tiles are distributed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The [catalogue](../research-pack-catalog.json) lists credits by layer and the [source register](../source-register.csv) documents the government datasets and licences. This release clips, colours or resamples the source data.

To regenerate, run the scripts in this directory with Python, GDAL, Pillow, NumPy and Shapely. Supply the licensed GSWA GDA2020 1:500,000 bedrock data archive and the matching GA natural watercourse grids. The acquisition script retrieves the regional GA SRTM DEM and the licensed GSWA and GA imagery. Watercourses are natural drainage lines rasterised from GA Surface Hydrology Regional 83107 with the GeoGoose regional renderer style.
