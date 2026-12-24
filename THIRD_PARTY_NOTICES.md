# Third-party notices

PoE Assistant is an unofficial, fan-made tool by **VanderoSkyo**, released under the [MIT license](LICENSE).

This product isn't affiliated with or endorsed by Grinding Gear Games in any way.
"Path of Exile" is a trademark of Grinding Gear Games.

## Downloaded at run time (not part of this repository or the installer)

| Project | License | Text |
|---|---|---|
| [Path of Building Community](https://github.com/PathOfBuildingCommunity/PathOfBuilding) - all calculations | MIT | [licenses/Path-of-Building.txt](licenses/Path-of-Building.txt) |

The app downloads its source into `%LOCALAPPDATA%\PoE Assistant\pob_core`. Some host functions in `pob_engine.py`
are stand-ins modelled on Path of Building's `HeadlessWrapper.lua`.

## Bundled in the installer and portable zip

| Component | License |
|---|---|
| [Python](https://www.python.org/) (with OpenSSL and other libraries it ships) | PSF License and others |
| [Tcl/Tk](https://www.tcl-lang.org/) | Tcl/Tk license (BSD-style) |
| [LuaJIT](https://luajit.org/) and [Lua](https://www.lua.org/) | MIT |
| [lupa](https://github.com/scoder/lupa) | MIT |
| [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter) | MIT |
| Roboto font (part of CustomTkinter) | Apache-2.0 |
| Alegreya Sans and Alegreya SC fonts (in `fonts`) - (c) The Alegreya Sans / Alegreya Project Authors | SIL OFL 1.1 ([Sans](licenses/Alegreya-Sans-font.txt), [SC](licenses/Alegreya-SC-font.txt)) |
| [darkdetect](https://github.com/albertosottile/darkdetect) | BSD-3-Clause |
| [packaging](https://github.com/pypa/packaging) | Apache-2.0 or BSD-2-Clause |
| [pyperclip](https://github.com/asweigart/pyperclip) | BSD-3-Clause |
| [requests](https://github.com/psf/requests) | Apache-2.0 |
| [urllib3](https://github.com/urllib3/urllib3) | MIT |
| [certifi](https://github.com/certifi/python-certifi) | MPL-2.0 (source available at the link) |
| [charset-normalizer](https://github.com/jawah/charset_normalizer) | MIT |
| [idna](https://github.com/kjd/idna) | BSD-3-Clause |
| [PyInstaller](https://pyinstaller.org/) bootloader | GPL-2.0 with an exception that allows distributing built programs under any license |

The full license texts are in the `licenses` folder of the installed application
(Python packages are copied there by `tools/collect_licenses.py` during the build).
