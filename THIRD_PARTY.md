# Third-party materials and model provenance

The [Apache license](LICENSE) applies to this project's own code and parameter files. Retain [NOTICE](NOTICE) and this attribution when redistributing the package. Third-party materials retain their own terms.

## Drawing backgrounds

[Water Sensitive Urban Design (WSUD) Standard Drawings](https://www.blacktown.nsw.gov.au/files/assets/public/v/1/environment/waterways/wsud-cc.pdf), pages 3–12 and 15–19. Attribution to Blacktown City Council http://www.blacktown.nsw.gov.au under [Creative Commons Attribution 3.0 Australia](https://creativecommons.org/licenses/by/3.0/au/). Selected drawing fragments were cropped, rescaled and composited with synthetic characters for 17,279 of 43,108 glyph samples. Blacktown City Council has not endorsed the model. No original sheets or training crops are distributed.

The training source SHA-256 is `011b95f34b23780d46e6aa19a747ce884d78a53bb3046afa82794992acd1c5a3`. The installed package also carries [the training notice](src/synapse_aec/pdf/training-notice.txt).

## Seven local parameter files

All seven are retained byte for byte from the 0.10.1 baseline. The [manifest](release-manifest.json) lists their SHA-256 digests under `src/synapse_aec/pdf/`.

| File | Use |
|---|---|
| stack-model.json | Stacked reference classification |
| second-look.npz | Secondary symbol checks |
| compact.npz | Compact elevation tab shapes |
| locator.npz | Head localization |
| reader.npz | Local identifier reading |
| glyphs.npz | Character recognition with the backgrounds credited above |
| raster31.npz | Restricted vocabulary raster reading |

The training tools used synthetic examples, including rasterized text. The glyph training record names Liberation Sans Regular and Bold, Liberation Serif, Liberation Mono, Open Sans Regular and CondLight, and DejaVu Sans. Font programs and training corpora are excluded. The real evaluation drawings are excluded from training and distribution.

## Runtime components

Python packages in [pyproject.toml](pyproject.toml) install separately under their respective licenses. These include Pydantic, pypdf, pdfminer.six, pypdfium2 with PDFium, Pillow, NumPy and OpenCV. Optional Tesseract and its language data come from the user's system. This wheel does not bundle those dependencies.
