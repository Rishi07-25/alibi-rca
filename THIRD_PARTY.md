# Third-party software

Alibi is MIT-licensed. It depends on the packages below; all licences are permissive and compatible with MIT.
Versions are those in `requirements.lock`. Licences were read from each installed package's metadata.

| package | version | licence | used for |
|---|---|---|---|
| pydantic, pydantic_core | 2.10.6, 2.27.2 | MIT | package and reply schemas |
| annotated-types | 0.8.0 | MIT | pydantic dependency |
| typing_extensions | 4.16.0 | PSF-2.0 | pydantic dependency |
| duckdb | 1.1.3 | MIT | replay sandbox |
| typer | 0.15.1 | MIT | command line |
| click | 8.5.1 | BSD-3-Clause | typer dependency |
| rich, markdown-it-py, mdurl, Pygments, shellingham | 15.0.0, 4.4.0, 0.1.2, 2.21.0, 1.5.4 | MIT, MIT, MIT, BSD-2-Clause, ISC | typer dependencies |
| Jinja2, MarkupSafe | 3.1.5, 3.0.4 | BSD-3-Clause | HTML report |
| PyYAML | 6.0.2 | MIT | config, playbooks, manifests |
| tzdata | 2026.6 | Apache-2.0 | time zones on systems without the full database |
| pytest, pluggy, iniconfig, packaging | 8.3.4, 1.7.0, 2.3.1, 26.4 | MIT, MIT, MIT, Apache-2.0 OR BSD-2-Clause | tests (dev only) |
| ruff | 0.9.4 | MIT | lint and format (dev only) |

Two fonts are copied into `alibi/ui/static/` so the dashboard works offline. Both are under the SIL Open Font License
1.1 (Latin subsets as served by Google Fonts, otherwise unchanged; licence texts are next to the files):

| font | file | licence text |
|---|---|---|
| IBM Plex Sans | `sans.woff2` | `sans-OFL.txt` |
| JetBrains Mono | `mono.woff2` | `mono-OFL.txt` |

No other third-party code or asset is copied into this repository.
