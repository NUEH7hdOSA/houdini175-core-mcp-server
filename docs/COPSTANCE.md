# COPstance integration investigation

Status: optional integration proposal only; NOT implemented, loaded or tested.

COPstance is a third-party native COP2 image-processing node package. The developer's site is https://copsubstance.com/ and the historical developer announcement https://www.sidefx.com/forum/topic/69233/ mentions Houdini 17.5 on Windows. This does not establish compatibility with the exact 17.5.460 Core build, current package downloads, or Python 2.7. Copernicus variants are a different target and must not be substituted.

Before execution, obtain an authentic compatible legacy build and confirm Core-compatible asset formats, licensing, dependencies and permitted generated-output use with the vendor. Native DLL ABI, OpenCL/driver requirements, memory limits and edition restrictions remain unverified. Historical fixes include crashes/memory leaks; see https://www.sidefx.com/forum/topic/69233/?page=2 . No vendor package is bundled or automatically installed.

A possible future adapter would expose fixed recipe IDs, exact allow-listed node types, bounded numeric parameters and resolution, one frame, a time budget, and a new dedicated output directory. No arbitrary Python/HScript, expressions, asset loading or caller-selected paths. COP2 file output is a candidate, pending local 17.5 node/parameter verification. Existing one-box GUI trial consent does not authorize loading this plugin.

Do not commit vendor DLLs, installers, HDAs, OTL/OTLLC/HDANC files, vendor assets/examples, registration files, purchase records or license codes. The project's MIT license covers its own code only; it does not relicense COPstance. Source visibility or perpetual-use licensing does not establish redistribution rights.
