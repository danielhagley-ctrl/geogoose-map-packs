# GeoGoose research pack downloads

The Eastern Goldfields pack is available in GeoGoose Android from the Research layers menu. Its bounds are 120.1° to 122.85° east and 31.85° to 28.2° south, covering Coolgardie, Kalgoorlie-Boulder, Menzies, Leonora and Laverton. Tiles are aligned to the Web Mercator XYZ grid. Magnetics has native tiles through zoom 10, and the other layers through zoom 11.

The data are distributed under [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/). The [catalogue](research-pack-catalog.json) lists the credits by layer and the [source register](source-register.csv) lists the government datasets and licences. This regional release clips, colours or resamples the source data. Hillshade is a northwest-lit transparent relief overlay derived from the Geoscience Australia SRTM DEM. The original small test packs remain available at their earlier URLs for compatibility.

## Rebuild

Run the scripts with Python, GDAL bindings, Pillow and NumPy. The packager takes the licensed GSWA 1:500,000 GDA2020 bedrock download and the standard GeoGoose Android watercourse assets directory as inputs.

```sh
python3 scripts/fetch_eastern.py
python3 scripts/package_eastern.py --bedrock /path/to/GSWA-bedrock.zip --water /path/to/app/src/main/assets/watercourses
python3 scripts/check_eastern.py
```

Publish the catalogue and validated pack in the same commit. Change the version, exact size and SHA-256 in the catalogue when replacing this regional pack.
